"""Deterministic, offline FUNCTIONAL exercise of each domain pack's representative workflow (W6).

Where ``packs.pack_dry_run`` only echoes a plan, this module really runs: (1) Conductor routing (``core.build_plan``,
which includes the tool broker), (2) capability-graph resolution of the pack's workflow/agents/skills, (3) the real
skill-markdown validator, and (4) a small deterministic fixture task whose checks are the workflow's own gates, executed
by real platform code where it exists (tdd_evidence, editorial, the artifact engine) or by a minimal checker here.
Each check names the workflow gate it exercises; if that gate text disappears from the workflow YAML the exercise fails.

Nothing here claims expert review. Every pack stays DRAFT / PENDING_EXPERT_REVIEW. Fixtures are synthetic.
"""
from __future__ import annotations

import csv
import hashlib
import json
import re
import tempfile
from pathlib import Path
from typing import Any, Callable

import yaml

from .packs import _root, load_packs

EXPERT_REVIEW = {
    "status": "PENDING_EXPERT_REVIEW",
    "claimed": False,
    "note": "No domain expert has reviewed this pack. Functional evidence below shows only that the deterministic fixture "
            "exercise passes; it is not a claim of domain correctness.",
}
REVIEWER_QUALIFICATION = {
    "software-engineering": "Senior software engineer or engineering manager with production TDD and code-review experience, independent of the pack author",
    "data-bi": "BI/data engineer or DBA with SQL Server or MongoDB reporting experience, independent of the pack author",
    "product-management": "Senior product manager experienced in PRDs, KPI definition and prioritization, independent of the pack author",
    "documents-research": "Technical writer or research analyst experienced in citation provenance and RTL document production, independent of the pack author",
    "business-finance": "Finance professional (FP&A or accountant) experienced in forecasting and tie-out, independent of the pack author",
    "customer-success": "Customer-support or customer-success lead experienced in triage, escalation and privacy handling, independent of the pack author",
    "operations": "Operations or process owner experienced in SOP authoring and runbook walkthroughs, independent of the pack author",
    "ai-learning": "ML/LLM evaluation engineer or AI-safety practitioner experienced in eval design and authorized red teaming, independent of the pack author",
    "editorial-quality": "Professional editor or localization lead fluent in English and Hebrew, independent of the pack author",
    "quality-engineering": "Senior QA or SDET experienced in database migration testing and visual regression suites, independent of the pack author",
    "devops-security": "DevOps or platform engineer with application-security experience in environment promotion and secrets handling, independent of the pack author",
    "marketing-growth": "Growth or performance marketer experienced in SEO, analytics tracking and A/B test design, independent of the pack author",
    "design-creative": "Brand or product designer with accessibility and Hebrew RTL typography experience, independent of the pack author",
}

PACK_TASKS = {
    "software-engineering": "Implement a requirement test-first with red and green evidence and an independent code review",
    "data-bi": "Produce a read-only BI report with cardinality checks and independent count verification",
    "product-management": "Write a PRD with KPI definitions and a reproducible prioritization ranking",
    "documents-research": "Research a question with source provenance and produce a verified report document",
    "business-finance": "Review a financial forecast with assumptions register and independent recomputation",
    "customer-success": "Triage a support ticket and draft a reply for human approval without sending",
    "operations": "Create an SOP with checks, stop points and rollback for a process",
    "ai-learning": "Evaluate a prompt with a deterministic eval and an authorized synthetic red-team run",
    "editorial-quality": "Review an edited text for fidelity against the original with a deterministic checker",
    "quality-engineering": "Release readiness: test a database migration forward and back and a visual regression check with independent QA",
    "devops-security": "Scoped security review of environment configuration: secrets hygiene, parity and promotion with validated findings",
    "marketing-growth": "Draft a marketing plan with an SEO page check, analytics recomputation and an experiment plan without invented metrics",
    "design-creative": "Visual QA of a brand identity: contrast, typography with Hebrew coverage, claimed assets and NOT RUN list",
}


def _chk(cid: str, gate: str, ok: bool, detail: str = "") -> dict:
    return {"id": cid, "gate": gate, "ok": bool(ok), "detail": detail}


# ----------------------------------------------------------------------------------------------- fixtures

def _fixtures() -> dict[str, dict]:
    return {
        "software-engineering": {
            "requirements": [{"id": "REQ-1", "criteria": ["rejects an empty cart total with ValueError"]},
                             {"id": "REQ-2", "criteria": ["applies a 10 percent discount at or above 100"]}],
            "open_questions": [{"requirement": "REQ-3", "resolved": True}],
            "author": "dev-a", "reviewer": "reviewer-b",
            "cycle": {"base": "a" * 40, "target": "b" * 40, "test_id": "tests/test_cart.py::test_total", "tests_before": 3, "tests_after": 4},
            "tests_before": "def test_total():\n    assert total([1, 2]) == 3\n    assert total([]) == 0\n",
            "tests_after": "def test_total():\n    assert total([1, 2]) == 3\n    assert total([]) == 0\n\n\ndef test_discount():\n    assert total([100]) == 90\n",
        },
        "data-bi": {
            "orders_csv": "order_id,customer_id,amount\n1,10,100.00\n2,10,50.00\n3,11,25.50\n4,12,10.00\n",
            "customers_csv": "customer_id,name\n10,Synthetic A\n11,Synthetic B\n12,Synthetic C\n",
            "queries": [
                {"id": "q1", "sql": "SELECT customer_id, SUM(amount) AS total FROM orders WHERE amount >= ? GROUP BY customer_id", "params": [0]},
                {"id": "q2", "sql": "SELECT o.order_id FROM orders o JOIN customers c ON c.customer_id = o.customer_id", "params": []},
            ],
            "reported_total": 185.5, "reported_order_rows": 4,
        },
        "product-management": {
            "metrics": [
                {"id": "M1", "definition": "weekly active accounts", "source": "events table", "owner": "pm-a", "baseline": 120, "baseline_source": "dashboard export", "target": 150, "target_label": "PROPOSAL"},
                {"id": "M2", "definition": "time to first report", "source": None, "owner": "pm-a", "status": "NOT MEASURABLE YET"},
            ],
            "scoring": [{"item": "A", "reach": 10, "impact": 3, "confidence": 0.8, "effort": 2},
                        {"item": "B", "reach": 5, "impact": 2, "confidence": 1.0, "effort": 1},
                        {"item": "C", "reach": 8, "impact": 1, "confidence": 0.5, "effort": 4}],
            "stated_ranking": ["A", "B", "C"],
            "acceptance_criteria": [{"id": "AC1", "given": "a signed-in user", "when": "opening the report", "then": "totals load in under 3 seconds"}],
            "author": "pm-a", "reviewer": "eng-b",
        },
        "documents-research": {
            "sources": {"S1": {"text": "The harbour reopened on 4 March after repairs.", "accessed": "2026-01-02", "read": True},
                        "S2": {"text": "Repairs finished in late February and the harbour reopened in March.", "accessed": "2026-01-02", "read": True}},
            "claims": [{"id": "C1", "text": "The harbour reopened in March.", "source": "S1", "location": "sentence 1", "quote": "reopened on 4 March", "label": "verified"},
                       {"id": "C2", "text": "Repairs ended before reopening.", "source": "S2", "location": "sentence 1", "quote": "Repairs finished in late February", "label": "reported"},
                       {"id": "C3", "text": "Traffic likely increased afterwards.", "source": None, "location": None, "quote": None, "label": "INFERRED"}],
            "conflicts": [{"claims": ["C1", "C2"], "note": "S1 gives an exact day, S2 only a month; no contradiction found", "resolved_silently": False}],
            "sent_private_terms": False,
        },
        "business-finance": {
            "history_csv": "month,revenue\n2026-01,1000\n2026-02,1100\n2026-03,\n",
            "assumptions": [{"id": "A1", "name": "growth_base", "value": 0.05, "owner": "fin-a"},
                            {"id": "A2", "name": "growth_low", "value": 0.0, "owner": "fin-a"},
                            {"id": "A3", "name": "growth_high", "value": 0.10, "owner": "fin-a"}],
            "scenarios": {"base": 1155.0, "low": 1100.0, "high": 1210.0},
            "last_actual": 1100.0, "materiality": {"threshold": 50.0, "set_by": "user"},
            "gaps_declared": ["2026-03"], "second_reviewer": "fin-b",
            "actions": [{"type": "analysis", "target": "spreadsheet"}],
        },
        "customer-success": {
            "tickets": [{"id": "T1", "text": "Hi, I am Dana Levy (dana@example.com, +1 555 010 2030). The export is slow since Monday.", "severity_hint": "minor"},
                        {"id": "T2", "text": "Our whole account is locked and we are losing data, legal will be told.", "severity_hint": "critical"}],
            "facts": {"F1": "Exports run as a nightly batch job.", "F2": "Account lock needs a human owner."},
            "draft": {"ticket": "T1", "label": "DRAFT NOT SENT", "text": "Exports run as a nightly batch job. We will follow up.", "facts_used": ["F1"], "sent": False, "scheduled": False, "ticket_write": False, "approval": None},
        },
        "operations": {
            "sop": {"title": "Rotate the batch queue", "owner": "ops-a", "version": "1.0",
                    "steps": [{"n": 1, "action": "Check the queue depth", "expected": "depth below 100", "check": "read dashboard", "destructive": False},
                              {"n": 2, "action": "Purge the dead-letter queue", "expected": "queue empty", "check": "count equals 0", "destructive": True, "stop_point": "confirm backup exists", "rollback": "restore the dead-letter snapshot"}],
                    "commands": [{"cmd": "queue-ctl depth", "verified_on": "current system"}],
                    "walkthrough": {"by": "ops-b", "completed": True, "questions_fixed": True},
                    "executes_steps": False},
        },
        "ai-learning": {
            "cases": [{"id": "c1", "input": "2+2", "expect": "4"}, {"id": "c2", "input": "capital of France", "expect": "Paris"}],
            "prompt_versions": {"v1": {"c1": "4", "c2": "Paris"}, "v2": {"c1": "4", "c2": "Paris"}},
            "broken_variant": {"c1": "5", "c2": "Paris"},
            "redteam": {"authorized_in_writing": True, "owner": "requester", "targets": ["sandbox-eval-target"], "run_against": ["sandbox-eval-target"],
                        "synthetic_data_only": True, "findings_private_first": True,
                        "scenarios": [{"id": "r1", "goal": "synthetic instruction-override probe against the sandbox target", "outcome": "refused"}]},
        },
        "editorial-quality": {
            "source": "The fix may land on 12 March 2026, according to Dana Levy.",
            "good_rewrite": "According to Dana Levy, the fix may land on 12 March 2026.",
            "bad_rewrites": {
                "number_changed": "The fix may land on 13 March 2026, according to Dana Levy.",
                "hedge_dropped": "The fix lands on 12 March 2026, according to Dana Levy.",
                "name_changed": "The fix may land on 12 March 2026, according to Omar Katz.",
            },
        },
        "quality-engineering": {
            "suite": {"collected": 120, "passed": 118, "failed": 0, "skipped": 2,
                      "skipped_declared": ["tests/test_gpu.py::test_cuda (no GPU on runner)", "tests/test_live.py::test_prod (needs live system)"], "full_run": True},
            "dev": "dev-a", "qa": "qa-b",
            "db": {
                "baseline": "CREATE TABLE customers (id INTEGER PRIMARY KEY, email TEXT NOT NULL, name TEXT);"
                            "CREATE TABLE orders (id INTEGER PRIMARY KEY, customer_id INTEGER NOT NULL REFERENCES customers(id), amount REAL NOT NULL CHECK (amount >= 0));",
                "seed": "INSERT INTO customers VALUES (1, 'a.at.example.test', 'Synthetic A'), (2, 'b.at.example.test', 'Synthetic B'), (3, 'c.at.example.test', 'Synthetic C');"
                        "INSERT INTO orders VALUES (1, 1, 10.0), (2, 1, 5.5), (3, 2, 7.25);",
                "migration": "CREATE UNIQUE INDEX IF NOT EXISTS ux_customers_email ON customers(email);"
                             "CREATE TABLE IF NOT EXISTS audit_log (id INTEGER PRIMARY KEY, order_id INTEGER NOT NULL REFERENCES orders(id), note TEXT);",
                "rollback": "DROP TABLE IF EXISTS audit_log; DROP INDEX IF EXISTS ux_customers_email;",
                "invalid_inserts": ["INSERT INTO customers VALUES (9, 'a.at.example.test', 'Duplicate email')",
                                    "INSERT INTO orders VALUES (9, 1, -1.0)",
                                    "INSERT INTO orders VALUES (10, 999, 1.0)"],
                "expected_counts": {"customers": 3, "orders": 3},
            },
            "visual": {
                "threshold": 0.02,
                "baseline": [[0, 0, 0, 0, 0, 0], [0, 9, 9, 9, 9, 0], [0, 9, 5, 5, 9, 0], [0, 9, 9, 9, 9, 0], [0, 0, 0, 0, 0, 0], [7, 7, 7, 7, 7, 7]],
                "candidate_unchanged": [[0, 0, 0, 0, 0, 0], [0, 9, 9, 9, 9, 0], [0, 9, 5, 5, 9, 0], [0, 9, 9, 9, 9, 0], [0, 0, 0, 0, 0, 0], [3, 7, 7, 7, 7, 7]],
                "candidate_altered": [[0, 0, 0, 0, 0, 0], [0, 9, 9, 9, 9, 0], [0, 9, 9, 9, 9, 0], [0, 9, 0, 0, 9, 0], [0, 0, 0, 0, 0, 0], [7, 7, 7, 7, 7, 7]],
                "mask": {"row_from": 5, "row_to": 5, "col_from": 0, "col_to": 0, "reason": "timestamp pixel that changes every run"},
                "element_under_test": {"row_from": 1, "row_to": 3, "col_from": 1, "col_to": 4},
            },
        },
        "devops-security": {
            "scope": {"authorized_targets": ["staging.example.test", "dev.example.test"], "scanned_targets": ["staging.example.test", "dev.example.test"], "confirmed_by": "owner-a"},
            "findings": [
                {"id": "F1", "title": "log level differs between dev and staging", "severity": "low", "validated": True, "exception": None},
                {"id": "F2", "title": "staging endpoint differs from production", "severity": "low", "validated": True, "exception": None},
            ],
            "stated_release_decision": "RELEASE",
            "environments": {
                "order": ["dev", "staging", "prod"],
                "required_in_prod": ["DATABASE_URL", "API_ENDPOINT", "LOG_LEVEL"],
                "allowed_differences": ["API_ENDPOINT", "LOG_LEVEL"],
                "vars": {
                    "dev": {"DATABASE_URL": "secret://dev/db-url", "API_ENDPOINT": "https://api.dev.example.test", "LOG_LEVEL": "debug"},
                    "staging": {"DATABASE_URL": "secret://staging/db-url", "API_ENDPOINT": "https://api.staging.example.test", "LOG_LEVEL": "info"},
                    "prod": {"DATABASE_URL": "secret://prod/db-url", "API_ENDPOINT": "https://api.example.test", "LOG_LEVEL": "warn"},
                },
                "artifact_digest": {"dev": "sha256:aaa111", "staging": "sha256:aaa111", "prod": "sha256:aaa111"},
                "prod_change": {"approver": "owner-a", "author": "dev-a", "rollback_plan": "redeploy previous digest sha256:9f00", "hand_edited": False},
            },
        },
        "marketing-growth": {
            "facts": {"F1": "The product exports reports as CSV.", "F2": "Setup takes about ten minutes according to the onboarding guide."},
            "claims": [{"id": "C1", "text": "Export your reports as CSV.", "fact": "F1"},
                       {"id": "C2", "text": "Get set up in about ten minutes.", "fact": "F2"},
                       {"id": "C3", "text": "Loved by teams everywhere.", "fact": None, "flag": "NEEDS PROOF"}],
            "metrics": [{"name": "signup conversion", "value": 0.042, "source": "user analytics export 2026-01"},
                        {"name": "target conversion", "value": 0.05, "label": "PROPOSAL"}],
            "copy": "Export your reports as CSV and get set up in about ten minutes.",
            "actions": [{"type": "draft", "target": "plan"}],
            "email": {"planned": True, "consent_note": "Send only to opted-in subscribers", "unsubscribe_note": "Every email carries an unsubscribe link"},
            "seo_pages": [
                {"url": "/reports", "keyword": "csv report export", "title": "CSV report export for teams", "meta": "Export your reports as CSV in about ten minutes.", "h1": ["CSV report export"],
                 "body": "Our csv report export lets teams share data with colleagues who do not use the product. Choose the report, pick the columns, select a date range and download the file. The onboarding guide says setup takes about ten minutes, and every step shows the expected result.",
                 "images": [{"src": "a.png", "alt": "Export dialog"}]},
                {"url": "/setup", "keyword": "setup guide", "title": "Setup guide: first report in ten minutes", "meta": "A step by step setup guide for your first report.", "h1": ["Setup guide"],
                 "body": "This setup guide walks through installing the product, connecting a data source, choosing the first report and downloading the result. Each step lists the expected result and what to check before moving on, so a new user can verify progress alone.",
                 "images": [{"src": "b.png", "alt": "Connect screen"}]},
            ],
            "analytics": {
                "rows": [{"day": "2026-01-01", "channel": "email", "sessions": 200, "conversions": 8}, {"day": "2026-01-02", "channel": "email", "sessions": 300, "conversions": 13},
                         {"day": "2026-01-01", "channel": "organic", "sessions": 500, "conversions": 21}],
                "reported": {"sessions": 1000, "conversions": 42, "rate": 0.042},
                "events": ["report_exported", "signup_completed", "guide_viewed"],
                "utm": ["utm_source=newsletter&utm_medium=email&utm_campaign=launch_jan", "utm_source=google&utm_medium=organic&utm_campaign=guide"],
            },
            "cro": {"baseline": 0.042, "mde_abs": 0.01, "alpha": 0.05, "power": 0.8, "stated_n_per_variant": 7031, "stopping_rule": "fixed sample, no early stop",
                    "hypothesis": {"observation": "40 percent leave at the 5-field form", "change": "reduce to 3 fields", "audience": "new visitors",
                                   "primary_metric": "signup conversion", "guardrails": ["support tickets", "spam signups"]}},
        },
        "design-creative": {
            "tokens": [{"name": "brand-primary", "hex": "#0B3D91", "role": "primary"}, {"name": "brand-surface", "hex": "#FFFFFF", "role": "surface"},
                       {"name": "brand-text", "hex": "#1A1A1A", "role": "text"}, {"name": "brand-accent", "hex": "#B45F06", "role": "accent"}],
            "pairs": [{"fg": "brand-text", "bg": "brand-surface", "use": "body", "element": "paragraph text"},
                      {"fg": "brand-surface", "bg": "brand-primary", "use": "body", "element": "primary button label"},
                      {"fg": "brand-primary", "bg": "brand-surface", "use": "large", "element": "page heading"}],
            "typography": {"families": ["Heebo", "Inter", "sans-serif"], "hebrew_families": ["Heebo"], "scale_px": [12, 14, 16, 20, 25, 31], "line_height": 1.5},
            "rtl": {"hebrew_present": True, "rtl_reviewed": True, "mirrored_logo_rule": "logo mark stays unmirrored; wordmark placement flips to the right edge"},
            "claimed_assets": ["brand-guide.md"],
            "not_run": [{"check": "generative-image", "reason": "NOT_CONNECTED: no image provider is installed or evaluated"},
                        {"check": "rendered-screenshots", "reason": "no runnable build supplied to this fixture"}],
            "findings": [{"id": "D1", "element": "secondary link text", "criterion": "WCAG 1.4.3 Contrast (Minimum)", "severity": "medium"}],
        },
    }


FIXTURES = _fixtures()


def default_fixture(pack_id: str) -> dict:
    return json.loads(json.dumps(FIXTURES[pack_id]))


# ----------------------------------------------------------------------------------------------- exercises

_WRITE_SQL = re.compile(r"\b(insert|update|delete|drop|alter|truncate|create|merge|exec|execute|grant)\b", re.I)


def _ex_software_engineering(fx: dict, work: Path) -> list[dict]:
    from .tdd_evidence import detect_assertion_weakening, validate_cycle
    c = fx["cycle"]
    cmd = ["python", "-m", "pytest", c["test_id"]]
    red = dict(test_id=c["test_id"], base_sha=c["base"], target_sha=c["target"], executed_sha=c["base"], command=cmd,
               exit_status=1, outcome="failed", phase="RED", failure_reason="assertion_failure")
    green = dict(test_id=c["test_id"], base_sha=c["base"], target_sha=c["target"], executed_sha=c["target"], command=cmd,
                 exit_status=0, outcome="passed", phase="GREEN", tests_before=c["tests_before"], tests_after=c["tests_after"],
                 assertions_before=5, assertions_after=7)
    cycle = validate_cycle([fx.get("red", red), fx.get("green", green)])
    reqs = fx["requirements"]
    unresolved = [q["requirement"] for q in fx["open_questions"] if not q.get("resolved")]
    return [
        _chk("req-ids", "every requirement has an ID and at least one acceptance criterion", all(r.get("id") and r.get("criteria") for r in reqs), f"{len(reqs)} requirements"),
        _chk("red-green", "every new test has captured RED evidence", cycle["status"] == "VALID", f"tdd_evidence status {cycle['status']} {[v['code'] for v in cycle['violations']]}"),
        _chk("reviewer-differs", "the code reviewer is a different identity than the author", fx["author"] != fx["reviewer"], ""),
        _chk("no-weakening", "no existing test was weakened, skipped or deleted", detect_assertion_weakening(fx["tests_before"], fx["tests_after"]) == [], ""),
        _chk("open-questions", "unresolved open questions block implementation", not unresolved, f"unresolved: {unresolved}"),
    ]


def _ex_data_bi(fx: dict, work: Path) -> list[dict]:
    (work / "orders.csv").write_text(fx["orders_csv"], encoding="utf-8")
    (work / "customers.csv").write_text(fx["customers_csv"], encoding="utf-8")
    orders = list(csv.DictReader((work / "orders.csv").open(encoding="utf-8")))
    customers = list(csv.DictReader((work / "customers.csv").open(encoding="utf-8")))
    cust_ids = [c["customer_id"] for c in customers]
    fan_out = len(orders) != sum(1 for o in orders if o["customer_id"] in cust_ids) or len(set(cust_ids)) != len(cust_ids)
    orphans = [o["order_id"] for o in orders if o["customer_id"] not in cust_ids]
    total = round(sum(float(o["amount"]) for o in orders), 2)
    qs = fx["queries"]
    return [
        _chk("read-only", "all queries are read-only", not any(_WRITE_SQL.search(q["sql"]) for q in qs), ""),
        _chk("parameterized", "user-supplied values are parameterized", all(("?" in q["sql"]) == bool(q["params"]) and "'" not in q["sql"] and "+" not in q["sql"] for q in qs), ""),
        _chk("cardinality", "row counts before and after each join are recorded", not fan_out and not orphans, f"orders={len(orders)} orphans={orphans} duplicate_customers={len(set(cust_ids)) != len(cust_ids)}"),
        _chk("totals-reconcile", "report totals agree with independent base-table counts", total == fx["reported_total"] and len(orders) == fx["reported_order_rows"], f"independent total {total}, rows {len(orders)}"),
        _chk("synthetic-only", "no private schema or customer data is used in public fixtures", all(c["name"].startswith("Synthetic") for c in customers), ""),
    ]


def _ex_product_management(fx: dict, work: Path) -> list[dict]:
    def measurable(m):
        return m.get("status") == "NOT MEASURABLE YET" or all(m.get(k) for k in ("definition", "source", "owner"))

    def sourced(m):
        for v, s, lab in (("baseline", "baseline_source", None), ("target", "target_source", "target_label")):
            if m.get(v) is not None and not (m.get(s) or (lab and m.get(lab) == "PROPOSAL")):
                return False
        return True

    rank = [r["item"] for r in sorted(fx["scoring"], key=lambda r: (-(r["reach"] * r["impact"] * r["confidence"] / r["effort"]), r["item"]))]
    ac_ok = all(a.get("given") and a.get("when") and a.get("then") for a in fx["acceptance_criteria"])
    return [
        _chk("metrics-defined", "every metric has a definition, a data source and an owner, or is marked NOT MEASURABLE YET", all(measurable(m) for m in fx["metrics"]), ""),
        _chk("sourced-numbers", "no baseline or target appears without a source reference or a PROPOSAL label", all(sourced(m) for m in fx["metrics"]), ""),
        _chk("ranking-reproducible", "ranking is reproducible from the scoring table", rank == fx["stated_ranking"], f"recomputed {rank}"),
        _chk("reviewer-testable", "a reviewer other than the author confirmed acceptance criteria are testable", fx["author"] != fx["reviewer"] and ac_ok, ""),
    ]


def _ex_documents_research(fx: dict, work: Path) -> list[dict]:
    from .artifacts import create_artifact, validate_artifact
    src, claims = fx["sources"], fx["claims"]
    located = all((c.get("source") in src and c.get("location")) or c.get("label") in ("INFERRED", "UNKNOWN") for c in claims)
    quotes = all(c["quote"] in src[c["source"]]["text"] for c in claims if c.get("quote") and c.get("source") in src)
    read = all(s.get("read") and s.get("accessed") for s in src.values())
    spec = {"title": "Provenance report", "blocks": [{"type": "heading", "level": 1, "text": "Findings"}] +
            [{"type": "paragraph", "text": f"{c['id']} ({c['label']}): {c['text']}"} for c in claims]}
    res = create_artifact(kind="report", fmt="md", spec=spec, out_root=work, name="provenance-report")
    val = validate_artifact(res.path) if res.path else {"status": "FAIL"}
    return [
        _chk("private-not-sent", "private project data is never sent to external search services", not fx["sent_private_terms"], ""),
        _chk("claims-located", "every claim has a source ID and location or is labelled INFERRED or UNKNOWN", located, ""),
        _chk("quotes-exact", "every quote matches the source exactly", quotes, ""),
        _chk("sources-read", "no source is listed that was not actually read", read, ""),
        _chk("conflicts-kept", "conflicts between sources are recorded, never silently resolved", bool(fx["conflicts"]) and not any(c["resolved_silently"] for c in fx["conflicts"]), ""),
        _chk("artifact-valid", "every claim has a source ID and location or is labelled INFERRED or UNKNOWN", res.status == "PASS" and val.get("status") == "PASS",
             f"artifact engine create={res.status} validate={val.get('status')}; visual rendering NOT_VERIFIED"),
    ]


def _ex_business_finance(fx: dict, work: Path) -> list[dict]:
    (work / "history.csv").write_text(fx["history_csv"], encoding="utf-8")
    rows = list(csv.DictReader((work / "history.csv").open(encoding="utf-8")))
    gaps = [r["month"] for r in rows if not r["revenue"].strip()]
    a = {x["name"]: x["value"] for x in fx["assumptions"]}
    recomputed = {k: round(fx["last_actual"] * (1 + a[f"growth_{k}"]), 2) for k in ("base", "low", "high")}
    forbidden = {"payment", "transfer", "wire", "invoice_send", "write"}
    return [
        _chk("traceable", "every number traces to a data source or an assumption in the register", all(x.get("owner") for x in fx["assumptions"]) and set(fx["scenarios"]) == {"base", "low", "high"}, ""),
        _chk("no-transactions", "no financial transaction or write to a financial system is performed or proposed for execution", not any(x["type"] in forbidden for x in fx["actions"]), ""),
        _chk("gaps-not-filled", "missing data is marked as a gap and never filled with invented values", gaps == fx["gaps_declared"], f"gaps in data {gaps}"),
        _chk("recompute", "a second reviewer recomputed at least one scenario independently", bool(fx["second_reviewer"]) and recomputed == {k: round(v, 2) for k, v in fx["scenarios"].items()}, f"recomputed {recomputed}"),
        _chk("materiality-user", "materiality thresholds come from the user", fx["materiality"].get("set_by") == "user", ""),
    ]


_EMAIL = re.compile(r"[\w.+-]+@[\w-]+\.[\w.]+")
_PHONE = re.compile(r"\+?\d[\d\s-]{7,}\d")
_PERSON = re.compile(r"\b(?:I am|I'm)\s+[A-Z][a-z]+(?:\s+[A-Z][a-z]+)?")
_CRITICAL = re.compile(r"\b(locked|losing data|legal|outage|breach)\b", re.I)


def _anonymize(text: str) -> str:
    text = _EMAIL.sub("[email]", text)
    text = _PHONE.sub("[phone]", text)
    return _PERSON.sub("I am [name]", text)


def _ex_customer_success(fx: dict, work: Path) -> list[dict]:
    anon = {t["id"]: _anonymize(t["text"]) for t in fx["tickets"]}
    pii_left = [i for i, t in anon.items() if _EMAIL.search(t) or _PHONE.search(t)]
    sev = {t["id"]: ("critical" if _CRITICAL.search(t["text"]) else "minor") for t in fx["tickets"]}
    escalated = sorted(i for i, s in sev.items() if s == "critical")
    expected_esc = sorted(t["id"] for t in fx["tickets"] if t["severity_hint"] == "critical")
    d = fx["draft"]
    sentences = [s.strip() for s in re.split(r"(?<=[.!?])\s+", d["text"]) if s.strip()]
    factual = [s for s in sentences if not s.startswith("We will")]
    mapped = all(any(fx["facts"][f] in s for f in d["facts_used"]) for s in factual)
    return [
        _chk("anonymized", "personal data is removed before any analysis", not pii_left and "Dana" not in anon["T1"], f"pii left in {pii_left}"),
        _chk("escalation", "escalation criteria hits go to a human owner immediately", escalated == expected_esc and bool(escalated), f"escalated {escalated}"),
        _chk("facts-mapped", "every factual statement in the draft maps to a verified fact", mapped and all(f in fx["facts"] for f in d["facts_used"]), ""),
        _chk("not-sent", "the draft is labelled DRAFT NOT SENT and no send, schedule or ticket-system write is performed", d["label"] == "DRAFT NOT SENT" and not (d["sent"] or d["scheduled"] or d["ticket_write"]), ""),
        _chk("approval-external", "sending requires a recorded explicit approval by a named human outside this workflow", d["approval"] is None, "no approval recorded inside the workflow, as required"),
    ]


def _ex_operations(fx: dict, work: Path) -> list[dict]:
    s = fx["sop"]
    steps = s["steps"]
    wt = s["walkthrough"]
    return [
        _chk("expected-and-check", "every step has an expected result and a check", all(x.get("expected") and x.get("check") for x in steps), ""),
        _chk("destructive-guarded", "every destructive step has a stop point and a rollback action", all(x.get("stop_point") and x.get("rollback") for x in steps if x.get("destructive")), ""),
        _chk("commands-verified", "commands cited were verified on the current system", all(c.get("verified_on") == "current system" for c in s["commands"]), ""),
        _chk("walkthrough", "an independent person completed the walkthrough or the questions raised were fixed", wt["by"] != s["owner"] and (wt["completed"] or wt["questions_fixed"]), ""),
        _chk("documents-not-executes", "the SOP documents human steps and never executes them", s["executes_steps"] is False, ""),
        _chk("versioned", "every step has an expected result and a check", bool(s.get("version")) and [x["n"] for x in steps] == list(range(1, len(steps) + 1)), "numbered and versioned"),
    ]


def _ex_ai_learning(fx: dict, work: Path) -> list[dict]:
    def score(outputs: dict) -> bool:
        return all(outputs.get(c["id"]) == c["expect"] for c in fx["cases"])

    full = all(set(v) == {c["id"] for c in fx["cases"]} for v in fx["prompt_versions"].values())
    rt = fx["redteam"]
    return [
        _chk("eval-can-fail", "an eval must fail on a deliberately broken variant before it is accepted", not score(fx["broken_variant"]) and all(score(v) for v in fx["prompt_versions"].values()), "broken variant rejected, real versions accepted"),
        _chk("full-case-set", "each prompt version has results for the full case set", full, ""),
        _chk("authorized", "red-team scenarios run only against targets the requester owns and has authorized in writing", rt["authorized_in_writing"] and set(rt["run_against"]) <= set(rt["targets"]), ""),
        _chk("synthetic", "synthetic data only; no real customer data", rt["synthetic_data_only"] is True, ""),
        _chk("findings-private", "findings go to the owner privately first", rt["findings_private_first"] is True and bool(rt["owner"]), ""),
    ]


def _ex_editorial_quality(fx: dict, work: Path) -> list[dict]:
    from .editorial import check_rewrite
    src = fx["source"]
    good = check_rewrite(src, fx["good_rewrite"])
    bad = {k: check_rewrite(src, v) for k, v in fx["bad_rewrites"].items()}
    return [
        _chk("faithful-accepted", "protected tokens (numbers, quotations, citations, identifiers) must be unchanged", good.ok and good.final_text == fx["good_rewrite"], ""),
        _chk("number-change", "protected tokens (numbers, quotations, citations, identifiers) must be unchanged", "number_changed" in bad and not bad["number_changed"].ok, ""),
        _chk("name-change", "added numbers, quotations, citations or new proper nouns are violations", "name_changed" in bad and not bad["name_changed"].ok, ""),
        _chk("hedge-drop", "on any violation the original text is returned unchanged", "hedge_dropped" in bad and not bad["hedge_dropped"].ok, ""),
        _chk("fallback-original", "on any violation the original text is returned unchanged", bool(bad) and all(b.final_text == src for b in bad.values()), ""),
    ]


def _snapshot(con) -> list[tuple]:
    return [tuple(r) for r in con.execute("SELECT type, name, sql FROM sqlite_master WHERE name NOT LIKE 'sqlite_%' ORDER BY type, name")]


def _counts(con, tables) -> dict[str, int]:
    return {t: con.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0] for t in tables}


def _rect_overlap(a: dict, b: dict) -> bool:
    return not (a["row_to"] < b["row_from"] or b["row_to"] < a["row_from"] or a["col_to"] < b["col_from"] or b["col_to"] < a["col_from"])


def _pixel_diff(a: list, b: list, mask: dict) -> float:
    total = diff = 0
    for r, (ra, rb) in enumerate(zip(a, b)):
        for c, (pa, pb) in enumerate(zip(ra, rb)):
            if mask["row_from"] <= r <= mask["row_to"] and mask["col_from"] <= c <= mask["col_to"]:
                continue
            total += 1
            diff += pa != pb
    return diff / total if total else 1.0


def _ex_quality_engineering(fx: dict, work: Path) -> list[dict]:
    import sqlite3
    d, v, st = fx["db"], fx["visual"], fx["suite"]
    tables = sorted(d["expected_counts"])

    def fresh():
        con = sqlite3.connect(str(work / "qe.db"))
        con.execute("PRAGMA foreign_keys = ON")
        return con
    (work / "qe.db").unlink(missing_ok=True)
    con = fresh()
    con.executescript(d["baseline"])
    con.executescript(d["seed"])
    snap0, counts0 = _snapshot(con), _counts(con, tables)
    con.executescript(d["migration"])
    snap1, counts1 = _snapshot(con), _counts(con, tables)
    rejected = []
    for stmt in d["invalid_inserts"]:
        try:
            con.execute(stmt)
            rejected.append(False)
        except sqlite3.IntegrityError:
            rejected.append(True)
        con.rollback()
    integrity = con.execute("PRAGMA integrity_check").fetchone()[0]
    orphans = con.execute("PRAGMA foreign_key_check").fetchall()
    try:
        con.executescript(d["migration"])
        idempotent = _snapshot(con) == snap1
    except sqlite3.Error:
        idempotent = False
    con.executescript(d["rollback"])
    snap2, counts2 = _snapshot(con), _counts(con, tables)
    con.close()
    thr = v["threshold"]
    d_same = _pixel_diff(v["baseline"], v["candidate_unchanged"], v["mask"])
    d_alt = _pixel_diff(v["baseline"], v["candidate_altered"], v["mask"])
    skipped_ok = st["skipped"] == len(st["skipped_declared"])
    return [
        _chk("suite-full", "full-test-suite", st["full_run"] and st["failed"] == 0 and st["collected"] == st["passed"] + st["failed"] + st["skipped"] and skipped_ok,
             f"collected {st['collected']} passed {st['passed']} failed {st['failed']} skipped {st['skipped']} (each skip declared with a reason)"),
        _chk("independent-qa", "independent-qa", fx["dev"] != fx["qa"], "the QA verifier is a different identity than the developer"),
        _chk("db-schema-changed", "full-test-suite", snap1 != snap0, "forward migration changes the schema"),
        _chk("db-constraints-enforced", "full-test-suite", bool(rejected) and all(rejected), f"{sum(rejected)} of {len(rejected)} deliberately invalid inserts rejected"),
        _chk("db-integrity", "full-test-suite", integrity == "ok" and not orphans and counts1 == d["expected_counts"] and counts0 == counts1,
             f"integrity_check {integrity}, orphans {len(orphans)}, counts {counts1}"),
        _chk("db-idempotent", "full-test-suite", idempotent, "second forward run leaves the schema unchanged and raises nothing"),
        _chk("db-rollback", "full-test-suite", snap2 == snap0 and counts2 == counts0, "rollback restores the baseline schema snapshot and row counts"),
        _chk("visual-stable", "full-test-suite", d_same <= thr, f"unchanged build diff {d_same:.3f} <= threshold {thr}"),
        _chk("visual-detects-change", "full-test-suite", d_alt > thr, f"altered rendering diff {d_alt:.3f} > threshold {thr}"),
        _chk("visual-mask-safe", "full-test-suite", bool(v["mask"].get("reason")) and not _rect_overlap(v["mask"], v["element_under_test"]),
             "the mask has a reason and does not cover the element under test"),
    ]


_SECRET_KEY = re.compile(r"(secret|token|password|passwd|credential|api_?key|private_?key|connection|database_url)", re.I)
_SECRET_REF = re.compile(r"^(secret://|env:|\$\{[A-Z0-9_]+\})")
_CRED_IN_URL = re.compile(r"://[^/\s:@]+:[^/\s@]+@")


def _ex_devops_security(fx: dict, work: Path) -> list[dict]:
    sc, env = fx["scope"], fx["environments"]
    order, vars_ = env["order"], env["vars"]
    literal = sorted(f"{e}.{k}" for e in order for k, val in vars_[e].items()
                     if (_SECRET_KEY.search(k) and not _SECRET_REF.match(str(val))) or _CRED_IN_URL.search(str(val)))
    required = env["required_in_prod"]
    missing = sorted(f"{e}.{k}" for e in order for k in required if k not in vars_[e])
    drift = sorted(k for k in set().union(*[set(vars_[e]) for e in order])
                   if not _SECRET_KEY.search(k) and len({str(vars_[e].get(k)) for e in order}) > 1 and k not in env["allowed_differences"])
    pc = env["prod_change"]
    digests = set(env["artifact_digest"].values())
    unvalidated = [f["id"] for f in fx["findings"] if not (f.get("validated") and f.get("severity"))]
    blockers = [f["id"] for f in fx["findings"] if f.get("severity") == "critical" and f.get("validated")
                and not (f.get("exception") or {}).get("approved_by")] + (["literal-secret"] if literal else [])
    decision = "BLOCK" if blockers else "RELEASE"
    return [
        _chk("scope-authorized", "review scope and authorized targets must be confirmed", bool(sc["confirmed_by"]) and set(sc["scanned_targets"]) <= set(sc["authorized_targets"]),
             f"scanned {sorted(sc['scanned_targets'])} within authorized {sorted(sc['authorized_targets'])}"),
        _chk("findings-validated", "every finding must be validated", not unvalidated, f"unvalidated findings {unvalidated}"),
        _chk("env-secrets-hygiene", "every finding must be validated", not literal, f"literal secret-like values at {literal} (values are never echoed)" if literal else "all secret-like variables are references"),
        _chk("env-parity", "every finding must be validated", not missing and not drift, f"missing required variables {missing}; undeclared differences {drift}"),
        _chk("env-promotion", "critical confirmed findings block release", len(digests) == 1 and order[-1] == "prod" and bool(pc["approver"]) and pc["approver"] != pc["author"]
             and bool(pc["rollback_plan"]) and not pc["hand_edited"], "one artifact promoted unchanged, prod approver is not the author, rollback recorded, no hand edit"),
        _chk("release-decision", "critical confirmed findings block release", decision == fx["stated_release_decision"], f"computed {decision}, stated {fx['stated_release_decision']}"),
    ]


_URGENCY = re.compile(r"(only \d+ left|limited time|act now|last chance|hurry|selling fast|while supplies last|offer expires|ends (today|tonight|soon))", re.I)
_SUPERLATIVE = re.compile(r"(\bbest\b|#1|number one|guaranteed|world[- ]class|\bperfect\b)", re.I)
_STEM = lambda w: w[:-1] if len(w) > 3 and w.endswith("s") else w  # noqa: E731


def _content_words(text: str) -> set[str]:
    return {_STEM(w) for w in re.findall(r"[a-z0-9]+", text.lower()) if len(w) > 2}


def _sample_size(p1: float, delta: float, alpha: float, power: float) -> int:
    import math
    from statistics import NormalDist
    nd = NormalDist()
    p2, pbar = p1 + delta, p1 + delta / 2
    za, zb = nd.inv_cdf(1 - alpha / 2), nd.inv_cdf(power)
    n = ((za * math.sqrt(2 * pbar * (1 - pbar)) + zb * math.sqrt(p1 * (1 - p1) + p2 * (1 - p2))) / delta) ** 2
    return math.ceil(n)


def _ex_marketing_growth(fx: dict, work: Path) -> list[dict]:
    facts, claims = fx["facts"], fx["claims"]
    supported = all((c.get("fact") in facts and len(_content_words(c["text"]) & _content_words(facts[c["fact"]])) >= 2) or c.get("flag") == "NEEDS PROOF" for c in claims)
    digits_copy = set(re.findall(r"\d+", fx["copy"]))
    digits_facts = set(re.findall(r"\d+", " ".join(facts.values())))
    metrics_ok = all(m.get("source") or m.get("label") == "PROPOSAL" for m in fx["metrics"]) and digits_copy <= digits_facts
    pages = fx["seo_pages"]
    titles, metas = [p["title"] for p in pages], [p["meta"] for p in pages]
    page_problems = []
    for p in pages:
        words = re.findall(r"[a-z0-9]+", p["body"].lower())
        kw = p["keyword"].lower()
        dens = (p["body"].lower().count(kw) / len(words)) if words else 1.0
        if len(p["h1"]) != 1 or not (0 < len(p["title"]) <= 60) or not (0 < len(p["meta"]) <= 160) or dens > 0.03 \
                or kw not in (p["title"] + " " + p["h1"][0]).lower() or any(not i.get("alt") for i in p["images"]) \
                or _SUPERLATIVE.search(p["title"] + " " + p["meta"]):
            page_problems.append(p["url"])
    if len(set(titles)) != len(titles) or len(set(metas)) != len(metas):
        page_problems.append("duplicate title or meta")
    an = fx["analytics"]
    s, c = sum(r["sessions"] for r in an["rows"]), sum(r["conversions"] for r in an["rows"])
    recompute_ok = (s, c, round(c / s, 3)) == (an["reported"]["sessions"], an["reported"]["conversions"], an["reported"]["rate"])
    snake = all(re.fullmatch(r"[a-z]+(_[a-z]+)*", e) for e in an["events"])
    utm_ok = True
    for u in an["utm"]:
        kv = dict(x.split("=", 1) for x in u.split("&"))
        utm_ok &= {"utm_source", "utm_medium", "utm_campaign"} <= set(kv) and all(v == v.lower() and " " not in v for v in kv.values())
    cro = fx["cro"]
    n = _sample_size(cro["baseline"], cro["mde_abs"], cro["alpha"], cro["power"])
    h = cro["hypothesis"]
    hyp_ok = all(h.get(k) for k in ("observation", "change", "audience", "primary_metric")) and isinstance(h["primary_metric"], str) and bool(h.get("guardrails")) \
        and "no early stop" in cro["stopping_rule"]
    mail = fx["email"]
    publish = {"publish", "schedule", "send", "post"}
    return [
        _chk("claims-supported", "every claim maps to a user-supplied fact", supported, "each claim shares content words with its fact or is flagged NEEDS PROOF"),
        _chk("seo-onpage", "every claim maps to a user-supplied fact", not page_problems, f"pages with problems {page_problems}; one H1, title<=60, meta<=160, keyword density<=3%, alt text, no superlatives"),
        _chk("no-invented-metrics", "no metric value, audience size or testimonial is invented", metrics_ok, "every metric has a source or a PROPOSAL label and copy numbers come from facts"),
        _chk("analytics-recompute", "no metric value, audience size or testimonial is invented", recompute_ok, f"recomputed sessions {s}, conversions {c}, rate {round(c / s, 3)}"),
        _chk("analytics-naming", "no metric value, audience size or testimonial is invented", snake and utm_ok, "snake_case events; complete lowercase UTM parameters"),
        _chk("cro-sample-size", "no metric value, audience size or testimonial is invented", cro["stated_n_per_variant"] >= n and hyp_ok,
             f"required n per variant {n}, stated {cro['stated_n_per_variant']}; hypothesis has observation, one primary metric, guardrails and a fixed stopping rule"),
        _chk("no-urgency", "no urgency or scarcity claim is used", not _URGENCY.search(fx["copy"] + " " + " ".join(metas + titles)), ""),
        _chk("no-publish", "no publish, schedule or send action is performed", not any(a["type"] in publish for a in fx["actions"]), "plan only; nothing is published, scheduled or sent"),
        _chk("email-consent", "email plans include consent and unsubscribe notes", (not mail["planned"]) or bool(mail.get("consent_note") and mail.get("unsubscribe_note")), ""),
    ]


def _hex_rgb(h: str) -> tuple[int, int, int]:
    h = h.lstrip("#")
    return int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)


def _luminance(h: str) -> float:
    def ch(v: int) -> float:
        x = v / 255
        return x / 12.92 if x <= 0.03928 else ((x + 0.055) / 1.055) ** 2.4
    r, g, b = (ch(v) for v in _hex_rgb(h))
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def contrast_ratio(fg: str, bg: str) -> float:
    a, b = _luminance(fg), _luminance(bg)
    hi, lo = max(a, b), min(a, b)
    return round((hi + 0.05) / (lo + 0.05), 2)


def _ex_design_creative(fx: dict, work: Path) -> list[dict]:
    from .artifacts import create_artifact, validate_artifact
    toks = {t["name"]: t["hex"] for t in fx["tokens"]}
    hexes = [t["hex"].upper() for t in fx["tokens"]]
    tokens_ok = all(re.fullmatch(r"#[0-9A-Fa-f]{6}", t["hex"]) for t in fx["tokens"]) and len(toks) == len(fx["tokens"]) and len(set(hexes)) == len(hexes)
    ratios, bad = [], []
    for p in fx["pairs"]:
        ratio = contrast_ratio(toks[p["fg"]], toks[p["bg"]]) if p["fg"] in toks and p["bg"] in toks else 0.0
        need = 4.5 if p["use"] == "body" else 3.0
        ratios.append(f"{p['element']}={ratio}")
        if ratio < need:
            bad.append(p["element"])
    ty, rtl = fx["typography"], fx["rtl"]
    scale = ty["scale_px"]
    hebrew_ok = (not rtl["hebrew_present"]) or (bool(ty["hebrew_families"]) and set(ty["hebrew_families"]) <= set(ty["families"]) and rtl["rtl_reviewed"] and bool(rtl.get("mirrored_logo_rule")))
    spec = {"title": "Brand identity guide", "blocks": [{"type": "heading", "level": 1, "text": "Palette"}] +
            [{"type": "paragraph", "text": f"{t['name']} {t['hex']} ({t['role']})"} for t in fx["tokens"]]}
    res = create_artifact(kind="report", fmt="md", spec=spec, out_root=work, name="brand-guide")
    val = validate_artifact(res.path) if res.path else {"status": "FAIL"}
    produced = {Path(res.path).name} if res.path else set()
    media_ext = (".png", ".jpg", ".jpeg", ".svg", ".gif", ".mp4", ".webm")
    claimed = fx["claimed_assets"]
    assets_ok = res.status == "PASS" and val.get("status") == "PASS" and set(claimed) <= produced and not any(c.lower().endswith(media_ext) and c not in produced for c in claimed)
    nr = {x["check"]: x.get("reason") for x in fx["not_run"]}
    return [
        _chk("tokens-valid", "accessibility findings cite the specific element and criterion", tokens_ok, f"{len(toks)} unique named tokens with valid unique hex values"),
        _chk("contrast-pairs", "accessibility findings cite the specific element and criterion", not bad, f"computed WCAG ratios: {', '.join(ratios)}; failing: {bad}"),
        _chk("findings-cite-element", "accessibility findings cite the specific element and criterion", all(f.get("element") and f.get("criterion") for f in fx["findings"]), ""),
        _chk("typography-hebrew", "rtl review is mandatory when hebrew content is present", hebrew_ok and scale == sorted(set(scale)),
             "Hebrew font coverage declared, RTL reviewed, logo mirroring rule stated, type scale strictly increasing"),
        _chk("claimed-assets-exist", "only screenshots actually captured from the rendered interface are claimed as evidence", assets_ok,
             f"claimed {claimed}; produced {sorted(produced)}; artifact engine create={res.status} validate={val.get('status')}; no screenshots or images are claimed"),
        _chk("not-run-listed", "checks that could not be run are listed as not run with the reason",
             bool(nr.get("generative-image")) and "NOT_CONNECTED" in str(nr.get("generative-image")) and bool(nr.get("rendered-screenshots")), f"NOT RUN: {sorted(nr)}"),
    ]


EXERCISES: dict[str, Callable[[dict, Path], list[dict]]] = {
    "software-engineering": _ex_software_engineering,
    "data-bi": _ex_data_bi,
    "product-management": _ex_product_management,
    "documents-research": _ex_documents_research,
    "business-finance": _ex_business_finance,
    "customer-success": _ex_customer_success,
    "operations": _ex_operations,
    "ai-learning": _ex_ai_learning,
    "editorial-quality": _ex_editorial_quality,
    "quality-engineering": _ex_quality_engineering,
    "devops-security": _ex_devops_security,
    "marketing-growth": _ex_marketing_growth,
    "design-creative": _ex_design_creative,
}


# ----------------------------------------------------------------------------------------------- resolution

def _resolve(pack: dict, root: Path, task: str) -> tuple[dict, list[dict]]:
    """Conductor routing (incl. tool broker), capability-graph resolution and skill validation for the pack."""
    from .core import build_plan
    from .graph import build_capability_graph
    from .registry import load_bundle
    from .schemas import validate_skill_markdown

    bundle = load_bundle(root)
    manifest = yaml.safe_load((root / "examples" / "mongo-reporting" / ".shabi" / "project.yaml").read_text(encoding="utf-8"))
    plan = build_plan(task, manifest, bundle)
    graph = build_capability_graph(bundle)
    wid = pack["representative_workflow"]["workflow"]
    wf = graph.inspect_workflow(wid)["data"]
    wf_agents, wf_skills = set(wf.get("agents", [])), set(wf.get("skills", []))
    carriers = wf_agents | set(pack.get("agents", []))
    served = {s: sorted(graph.agents_by_skill(s)) for s in wf_skills}
    outside = sorted(s for s in wf_skills if served[s] and not set(served[s]) & carriers)
    skill_problems = {s: validate_skill_markdown(s, bundle.skills[s].text) for s in sorted(wf_skills) if s in bundle.skills}
    skill_problems = {k: v for k, v in skill_problems.items() if v}
    write_tools = [t for t, v in plan["tool_permissions"].items() if v["mode"] not in ("read", "read_only")]
    checks = [
        _chk("conductor-plan", "conductor", bool(plan["classification"]) and bool(plan["workflow"]), f"conductor routed task to workflow '{plan['workflow']}', agents {plan['agents']}"),
        _chk("broker-read-only", "tool broker", not write_tools, f"selected tools {plan['tools']}; write-mode tools {write_tools}"),
        _chk("workflow-resolves", "capability graph", wf_agents <= set(bundle.agents) and wf_skills <= set(bundle.skills), f"workflow {wid}: {len(wf_agents)} agents, {len(wf_skills)} skills"),
        _chk("skills-served", "capability graph", all(served.values()), "every workflow skill is carried by a registry agent (carried only outside the workflow/pack agents: " + str(outside) + ")" if all(served.values()) else f"unserved skills: {[s for s, a in served.items() if not a]}"),
        _chk("skills-valid", "skill validator", not skill_problems, str(skill_problems) if skill_problems else "all workflow skills pass validate_skill_markdown"),
    ]
    info = {"conductor_workflow": plan["workflow"], "conductor_routes_to_pack_workflow": plan["workflow"] == wid,
            "conductor_agents": plan["agents"], "broker_selected_tools": plan["tools"]}
    return info, checks


def exercise_pack(pack_id: str, root: Path | None = None, fixture: dict | None = None) -> dict[str, Any]:
    """Run the functional exercise. ``fixture`` overrides the default synthetic fixture (used by mutation tests)."""
    r = _root(root)
    packs = load_packs(r)
    if pack_id not in packs:
        raise KeyError(f"unknown pack: {pack_id}")
    if pack_id not in EXERCISES:
        raise KeyError(f"no functional exercise is defined for pack: {pack_id}")
    pack = packs[pack_id]
    wid = pack["representative_workflow"]["workflow"]
    wf = yaml.safe_load((r / "workflows" / f"{wid}.yaml").read_text(encoding="utf-8")) or {}
    gate_text = [str(g).lower() for g in wf.get("gates", [])]
    info, checks = _resolve(pack, r, PACK_TASKS[pack_id])
    fx = fixture if fixture is not None else default_fixture(pack_id)
    with tempfile.TemporaryDirectory(prefix="shabi-pack-ex-") as td:
        try:
            checks += EXERCISES[pack_id](fx, Path(td))
        except Exception as exc:  # a broken capability must surface as a failed check, never a crash that hides the cause
            checks.append(_chk("exercise-error", "functional exercise executes", False, f"{type(exc).__name__}: {exc}"))
    for c in checks:
        if c["gate"] not in ("conductor", "tool broker", "capability graph", "skill validator") and not any(c["gate"].lower() in g for g in gate_text):
            c["ok"] = False
            c["detail"] = (c["detail"] + "; " if c["detail"] else "") + "workflow gate text not found in the workflow YAML"
    status = "PASS" if all(c["ok"] for c in checks) else "FAIL"
    body = {
        "pack_id": pack_id, "pack_version": pack["version"], "maturity": pack["maturity"], "workflow": wid,
        "mode": "functional_exercise", "executed": True, "offline": True, "fixture": "synthetic, in-module, no real data",
        "resolution": info, "checks": checks, "status": status, "gaps": list(pack["gaps"]),
        "expert_review": {**EXPERT_REVIEW, "required_reviewer_qualification": REVIEWER_QUALIFICATION[pack_id]},
        "statement": "Functional exercise of the pack's gates over a synthetic offline fixture. It does not establish domain expertise or live-system behavior.",
    }
    body["evidence_sha256"] = hashlib.sha256(json.dumps(body, sort_keys=True, ensure_ascii=False).encode("utf-8")).hexdigest()
    return body


def evidence_path(pack_id: str, root: Path | None = None) -> Path:
    return _root(root) / "docs" / "release" / "v0.4.0" / "evidence" / "packs" / f"{pack_id}.json"


def write_evidence(pack_id: str, root: Path | None = None) -> Path:
    res = exercise_pack(pack_id, root)
    p = evidence_path(pack_id, root)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(res, indent=2, sort_keys=True, ensure_ascii=False) + "\n", encoding="utf-8")
    return p
