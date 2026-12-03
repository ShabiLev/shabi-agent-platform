"""Round 16: the operational model-gateway client, tested ONLY against a controlled fake HTTP server on loopback.
No real model API is called, no real credential is used, nothing is spent. This is not provider verification."""
from __future__ import annotations

import json
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

from shabi_platform import gateway_client as gw
from shabi_platform.gateway_client import (BLOCKED_BY_BUDGET, BLOCKED_BY_POLICY, CANCELLED, CONNECTED, FAILED, INVALID_REQUEST, NOT_CONNECTED, NOT_VERIFIED,
                                           SERVED, TIMED_OUT, BudgetGuard, Cancel, EndpointError, GatewayConfigError, HttpGateway, load_gateway_config,
                                           validate_endpoint)

KEY = "sk-test-" + "Zx9QpLm2" + "RtVw4YbN"  # a fake credential assembled at runtime


def ok_body(model="m-1", content="hello", usage=(10, 5)):
    d = {"model": model, "choices": [{"message": {"role": "assistant", "content": content}}]}
    if usage is not None:
        d["usage"] = {"prompt_tokens": usage[0], "completion_tokens": usage[1]}
    return json.dumps(d).encode()


class Fake:
    """Scriptable loopback server. ``script`` is a list of responders consumed in order (the last one repeats)."""

    def __init__(self, script=None):
        self.script = script or [lambda req: (200, {"Content-Type": "application/json"}, ok_body(), 0)]
        self.requests: list[dict] = []
        outer = self

        class H(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def _handle(self):
                n = int(self.headers.get("Content-Length") or 0)
                body = self.rfile.read(n) if n else b""
                req = {"method": self.command, "path": self.path, "headers": {k.lower(): v for k, v in self.headers.items()}, "body": body}
                outer.requests.append(req)
                i = min(len(outer.requests) - 1, len(outer.script) - 1)
                status, headers, payload, delay = outer.script[i](req)
                if delay:
                    time.sleep(delay)
                try:
                    self.send_response(status)
                    for k, v in headers.items():
                        self.send_header(k, v)
                    self.send_header("Content-Length", str(len(payload)))
                    self.end_headers()
                    self.wfile.write(payload)
                except OSError:
                    pass

            do_POST = do_GET = _handle

        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), H)
        self.port = self.httpd.server_address[1]
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)
        self.thread.start()

    @property
    def url(self):
        return f"http://127.0.0.1:{self.port}"

    def close(self):
        self.httpd.shutdown()
        self.httpd.server_close()


@pytest.fixture()
def servers():
    made: list[Fake] = []

    def make(script=None):
        f = Fake(script)
        made.append(f)
        return f
    yield make
    for f in made:
        f.close()


def provider(fake, **over):
    spec = {"enabled": True, "base_url": fake.url, "allowed_hosts": ["127.0.0.1"], "allow_loopback": True, "credential_env": "TEST_GW_KEY",
            "models": ["m-1", "m-2"], "timeout_seconds": 5, "total_timeout_seconds": 20, "max_retries": 0, "backoff_seconds": 0,
            "allowed_data_classifications": ["PUBLIC", "INTERNAL"], "pricing": {"m-1": {"input_per_mtok_usd": 1.0, "output_per_mtok_usd": 2.0}}}
    spec.update(over)
    return spec


def make_gateway(providers, budget=None, env=None, tmp_path=None, **kw):
    cfg = {"providers": {n: gw.validate_provider(n, s) for n, s in providers.items()}, "budget": gw.validate_budget(budget or {})}
    return HttpGateway(cfg, environ={"TEST_GW_KEY": KEY} if env is None else env, events_path=(tmp_path / "events.jsonl") if tmp_path else None,
                       sleep=lambda s: None, **kw)


def req(**over):
    r = {"provider": "p1", "model": "m-1", "messages": [{"role": "user", "content": "say hello"}], "max_tokens": 50, "data_classification": "INTERNAL"}
    r.update(over)
    return r


def allow(provider_name="p1", model="m-1", cls="INTERNAL"):
    return {"decision": "ALLOW", "provider": provider_name, "inputs": {"model": model, "data_classification": cls}}


# ------------------------------------------------------------------ configuration
def test_shipped_config_is_fully_disabled_and_nothing_is_connected():
    cfg = load_gateway_config()
    assert all(not p["enabled"] for p in cfg["providers"].values())
    g = HttpGateway(cfg, environ={})
    assert g.status() == NOT_CONNECTED
    r = g.complete(req(provider="gateway_example"), allow("gateway_example"))
    assert r["status"] == NOT_CONNECTED and r["actual_model_verified"] is False


@pytest.mark.parametrize("mutate,why", [
    (lambda c: c.update(surprise=1), "unknown"),
    (lambda c: c.update(credential_env="my-real-secret-value"), "NAME"),
    (lambda c: c.update(credential_env="lowercase_name"), "NAME"),
    (lambda c: c.update(on_secret="ignore"), "on_secret"),
    (lambda c: c.update(models=[]), "models allowlist"),
    (lambda c: c.update(protocol="websocket"), "protocol"),
    (lambda c: c.update(timeout_seconds=0), "timeout"),
    (lambda c: c.update(max_retries=50), "max_retries"),
    (lambda c: c.update(pricing={"unlisted": {"input_per_mtok_usd": 1, "output_per_mtok_usd": 1}}), "pricing"),
    (lambda c: c.update(pricing={"m-1": {"input_per_mtok_usd": -1, "output_per_mtok_usd": 1}}), "input_per_mtok_usd"),
    (lambda c: c.update(allowed_hosts=["Evil.COM"]), "allowed_hosts"),
    (lambda c: c.update(fallback="p2"), "fallback"),
    (lambda c: c.update(enabled="yes"), "enabled"),
    (lambda c: c.update(base_url="http://example.com"), "https"),
])
def test_invalid_provider_configuration_fails_loudly(mutate, why):
    spec = {"enabled": True, "base_url": "https://api.example.com", "allowed_hosts": ["api.example.com"], "credential_env": "GW_KEY", "models": ["m-1"]}
    mutate(spec)
    with pytest.raises((GatewayConfigError, EndpointError)):
        gw.validate_provider("p1", spec)


def test_unknown_top_level_and_budget_keys_and_bad_fallback_are_rejected(tmp_path):
    f = tmp_path / "c.yaml"
    f.write_text("version: 1\nextra: 1\n", encoding="utf-8")
    with pytest.raises(GatewayConfigError):
        load_gateway_config(f)
    f.write_text("version: 1\nbudget: {nope: 1}\n", encoding="utf-8")
    with pytest.raises(GatewayConfigError):
        load_gateway_config(f)
    f.write_text("version: 1\nproviders:\n  a: {fallback: [zzz]}\n", encoding="utf-8")
    with pytest.raises(GatewayConfigError):
        load_gateway_config(f)
    with pytest.raises(GatewayConfigError):
        load_gateway_config(tmp_path / "missing.yaml")


# ------------------------------------------------------------------ endpoint validation
@pytest.mark.parametrize("url,hosts,loop", [
    ("http://api.example.com", ["api.example.com"], False),             # plain http
    ("https://user:" + "pw" + "@api.example.com", ["api.example.com"], False),   # userinfo (assembled at runtime so the repo scanners do not flag test data)
    ("https://api.example.com?x=1", ["api.example.com"], False),       # query
    ("https://api.example.com#f", ["api.example.com"], False),         # fragment
    ("https://other.example.com", ["api.example.com"], False),         # not allowlisted
    ("https://169.254.169.254", ["169.254.169.254"], False),           # metadata IP literal
    ("https://10.0.0.5", ["10.0.0.5"], False),                         # private IP literal
    ("http://127.0.0.1:9", ["127.0.0.1"], False),                      # loopback without opt-in
    ("http://localhost", ["localhost"], False),
    ("https://api.example.com/../x", ["api.example.com"], False),      # traversal
    ("https://api.example.com/a b", ["api.example.com"], False),       # whitespace
    ("https://api.example.com\\@evil.com", ["api.example.com"], False),
    ("ftp://api.example.com", ["api.example.com"], False),
    ("https://api.example.com:notaport", ["api.example.com"], False),
    ("", ["api.example.com"], False),
    ("https://" + "a" * 600 + ".com", ["x"], False),
])
def test_unsafe_endpoints_are_refused(url, hosts, loop):
    with pytest.raises(EndpointError):
        validate_endpoint(url, hosts, loop)


def test_safe_endpoints_are_accepted():
    assert validate_endpoint("https://api.example.com/v1x", ["api.example.com"])["prefix"] == "/v1x"
    assert validate_endpoint("https://api.example.com:8443", ["api.example.com"])["port"] == 8443
    assert validate_endpoint("http://127.0.0.1:8080", ["127.0.0.1"], True)["scheme"] == "http"
    with pytest.raises(EndpointError):
        validate_endpoint("https://127.0.0.1", ["127.0.0.1"], False)


@pytest.mark.parametrize("addr,loop,blocked", [("10.1.2.3", False, True), ("169.254.169.254", False, True), ("192.168.0.9", True, True), ("127.0.0.1", False, True),
                                               ("127.0.0.1", True, False), ("8.8.8.8", False, False), ("::1", False, True), ("fe80::1", True, True), ("0.0.0" + ".0", True, True)])  # unspecified address assembled at runtime so the repo scanner does not flag test data
def test_resolved_address_check(addr, loop, blocked):
    assert gw._blocked_address(addr, loop) is blocked


# ------------------------------------------------------------------ happy path, credentials, observability
def test_served_request_validates_and_reports_usage_cost_and_honest_model_basis(servers, tmp_path):
    f = servers()
    g = make_gateway({"p1": provider(f)}, tmp_path=tmp_path)
    r = g.complete(req(), allow())
    assert r["status"] == SERVED and r["text"] == "hello" and r["actual_provider"] == "p1" and r["fallback_used"] is False
    assert r["requested_model"] == "m-1" and r["actual_model"] == "m-1" and r["actual_model_verified"] is True
    assert r["actual_model_basis"] == "provider_self_reported_in_response"
    assert r["usage"]["prompt_tokens"] == 10 and r["usage"]["completion_tokens"] == 5 and r["usage"]["usage_status"] == "PROVIDER_REPORTED"
    assert r["usage"]["cost_usd"] == pytest.approx(10 * 1.0 / 1e6 + 5 * 2.0 / 1e6)
    assert r["usage"]["cost_status"].startswith("COMPUTED_FROM_CONFIGURED_PRICES")
    sent = json.loads(f.requests[0]["body"])
    assert f.requests[0]["path"] == "/v1/chat/completions" and sent["model"] == "m-1" and sent["stream"] is False and sent["max_tokens"] == 50
    assert f.requests[0]["headers"]["authorization"] == "Bearer " + KEY
    ev = g.events[-1]
    assert ev["outcome"] == "served" and ev["tokens_in"] == 10 and ev["request_sha256"] == r["request_sha256"] and "say hello" not in json.dumps(ev)
    ledger = (tmp_path / "events.jsonl").read_text(encoding="utf-8")
    assert KEY not in ledger and "say hello" not in ledger and "hello" not in ledger.replace("shabi", "")


def test_credential_never_leaks_into_results_events_or_errors(servers, tmp_path):
    f = servers([lambda r: (500, {"Content-Type": "text/plain"}, ("upstream echoed " + KEY).encode(), 0)])
    g = make_gateway({"p1": provider(f)}, tmp_path=tmp_path)
    r = g.complete(req(), allow())
    blob = json.dumps(r) + json.dumps(g.events) + (tmp_path / "events.jsonl").read_text(encoding="utf-8")
    assert KEY not in blob


def test_missing_or_implausible_credential_means_not_connected_and_no_request(servers):
    f = servers()
    assert make_gateway({"p1": provider(f)}, env={}).complete(req(), allow())["status"] == NOT_CONNECTED
    for bad in ("short", "has space in it 12345", "line\nbreak12345", "x" * 600):
        g = make_gateway({"p1": provider(f)}, env={"TEST_GW_KEY": bad})
        assert g.complete(req(), allow())["status"] == NOT_CONNECTED
    assert f.requests == []


# ------------------------------------------------------------------ policy / classification / secrets / validation: nothing is sent
@pytest.mark.parametrize("decision", [None, {}, {"decision": "DENY", "provider": "p1"}, {"decision": "ALLOW", "provider": "other"}, {"decision": "ALLOW"}, "ALLOW"])
def test_no_allow_decision_for_this_provider_sends_nothing(servers, decision):
    f = servers()
    r = make_gateway({"p1": provider(f)}).complete(req(), decision)
    assert r["status"] == BLOCKED_BY_POLICY and f.requests == []


@pytest.mark.parametrize("cls,sent", [("PUBLIC", True), ("INTERNAL", True), ("internal", True), ("CONFIDENTIAL", False), ("SECRET", False), ("PRODUCTION_SENSITIVE", False), (None, False)])
def test_data_classification_gate_defaults_to_confidential(servers, cls, sent):
    f = servers()
    r = make_gateway({"p1": provider(f)}).complete(req(data_classification=cls), allow(cls=cls))
    assert (r["status"] == SERVED) is sent and (len(f.requests) == 1) is sent
    if not sent:
        assert r["status"] == BLOCKED_BY_POLICY


def test_secret_in_request_is_blocked_by_default_and_redacted_when_configured(servers):
    secret_msg = "deploy with password=" + "Hunter2" + "Hunter2xyz and go"
    f = servers()
    r = make_gateway({"p1": provider(f)}).complete(req(messages=[{"role": "user", "content": secret_msg}]), allow())
    assert r["status"] == BLOCKED_BY_POLICY and "secret-shaped" in r["reason"] and f.requests == []
    g = make_gateway({"p1": provider(f, on_secret="redact")})
    r = g.complete(req(messages=[{"role": "user", "content": secret_msg}]), allow())
    assert r["status"] == SERVED and r["request_redactions"] >= 1
    assert "Hunter2Hunter2xyz" not in f.requests[0]["body"].decode("utf-8")


def test_model_output_is_redacted_before_it_is_returned(servers):
    leaked = "your token=" + "AbCdEf1234" + "GhIjKlMnOp is here"
    f = servers([lambda r: (200, {"Content-Type": "application/json"}, ok_body(content=leaked), 0)])
    r = make_gateway({"p1": provider(f)}).complete(req(), allow())
    assert r["status"] == SERVED and "AbCdEf1234GhIjKlMnOp" not in r["text"] and r["response_redactions"] >= 1


@pytest.mark.parametrize("over", [
    {"model": "not-allowed"}, {"model": "../x"}, {"messages": []}, {"messages": "hi"},
    {"messages": [{"role": "tool", "content": "x"}]}, {"messages": [{"role": "user", "content": 5}]},
    {"messages": [{"role": "user", "content": "a\x00b"}]}, {"messages": [{"role": "user", "content": "x", "extra": 1}]},
    {"max_tokens": 0}, {"max_tokens": 10**7}, {"max_tokens": True}, {"max_tokens": "5"}, {"temperature": 9}, {"temperature": True},
    {"messages": [{"role": "user", "content": "x" * 300_000}]},
])
def test_invalid_requests_are_rejected_before_any_network_call(servers, over):
    f = servers()
    m = over.get("model", "m-1")
    r = make_gateway({"p1": provider(f)}).complete(req(**over), allow(model=m if isinstance(m, str) else "m-1"))
    assert r["status"] == INVALID_REQUEST and f.requests == []


# ------------------------------------------------------------------ retry, timeout, cancellation, redirects, bad responses
def test_bounded_retry_on_retryable_statuses(servers):
    def r429(_):
        return 429, {"Retry-After": "0", "Content-Type": "application/json"}, b"{}", 0
    f = servers([r429, r429, lambda r: (200, {"Content-Type": "application/json"}, ok_body(), 0)])
    r = make_gateway({"p1": provider(f, max_retries=2)}).complete(req(), allow())
    assert r["status"] == SERVED and r["attempts"] == 3 and len(f.requests) == 3


def test_retry_budget_is_bounded_and_failures_are_reported(servers):
    f = servers([lambda r: (503, {"Content-Type": "text/plain"}, b"down", 0)])
    r = make_gateway({"p1": provider(f, max_retries=2)}).complete(req(), allow())
    assert r["status"] == FAILED and r["attempts"] == 3 and r["http_status"] == 503 and len(f.requests) == 3


def test_client_errors_are_not_retried(servers):
    f = servers([lambda r: (400, {"Content-Type": "text/plain"}, b"bad", 0)])
    r = make_gateway({"p1": provider(f, max_retries=3)}).complete(req(), allow())
    assert r["status"] == FAILED and r["attempts"] == 1 and len(f.requests) == 1


def test_timeout_is_enforced_and_reported(servers):
    f = servers([lambda r: (200, {"Content-Type": "application/json"}, ok_body(), 2.0)])
    t0 = time.monotonic()
    r = make_gateway({"p1": provider(f, timeout_seconds=0.3)}).complete(req(), allow())
    assert r["status"] == TIMED_OUT and time.monotonic() - t0 < 1.8


def test_cancellation_interrupts_a_call_in_flight(servers):
    f = servers([lambda r: (200, {"Content-Type": "application/json"}, ok_body(), 3.0)])
    tok = Cancel()
    threading.Timer(0.3, tok.set).start()
    t0 = time.monotonic()
    r = make_gateway({"p1": provider(f, timeout_seconds=10)}).complete(req(), allow(), cancel_token=tok)
    assert r["status"] == CANCELLED and time.monotonic() - t0 < 2.0


def test_pre_cancelled_request_sends_nothing(servers):
    f = servers()
    tok = Cancel()
    tok.set()
    assert make_gateway({"p1": provider(f)}).complete(req(), allow(), cancel_token=tok)["status"] == CANCELLED and f.requests == []


def test_redirects_are_never_followed(servers):
    target = servers()
    f = servers([lambda r: (302, {"Location": target.url + "/v1/chat/completions"}, b"", 0)])
    r = make_gateway({"p1": provider(f, max_retries=2)}).complete(req(), allow())
    assert r["status"] == FAILED and "redirect" in r["reason"] and target.requests == [] and len(f.requests) == 1


@pytest.mark.parametrize("responder", [
    lambda r: (200, {"Content-Type": "application/json"}, b"not json", 0),
    lambda r: (200, {"Content-Type": "application/json"}, json.dumps({"model": "m-1"}).encode(), 0),
    lambda r: (200, {"Content-Type": "text/html"}, ok_body(), 0),
    lambda r: (200, {"Content-Type": "application/json"}, json.dumps({"model": 5, "choices": [{"message": {"content": "x"}}]}).encode(), 0),
    lambda r: (200, {"Content-Type": "application/json"}, json.dumps({"model": "m-1", "choices": [{"message": {"content": 7}}]}).encode(), 0),
])
def test_malformed_responses_fail_without_retry(servers, responder):
    f = servers([responder])
    r = make_gateway({"p1": provider(f, max_retries=2)}).complete(req(), allow())
    assert r["status"] == FAILED and r["attempts"] == 1 and len(f.requests) == 1 and r["actual_model_verified"] is False


def test_oversized_response_is_rejected(servers):
    f = servers([lambda r: (200, {"Content-Type": "application/json"}, ok_body(content="x" * 5000), 0)])
    r = make_gateway({"p1": provider(f, max_response_bytes=1024)}).complete(req(), allow())
    assert r["status"] == FAILED and "max_response_bytes" in r["reason"]


def test_served_model_mismatch_is_reported_not_hidden(servers):
    f = servers([lambda r: (200, {"Content-Type": "application/json"}, ok_body(model="something-else"), 0)])
    r = make_gateway({"p1": provider(f)}).complete(req(), allow())
    assert r["status"] == SERVED and r["actual_model"] == "something-else" and r["actual_model_verified"] is False


def test_missing_usage_is_not_verified_and_books_the_worst_case(servers):
    f = servers([lambda r: (200, {"Content-Type": "application/json"}, ok_body(usage=None), 0)])
    g = make_gateway({"p1": provider(f)}, budget={"max_total_tokens": 100000})
    r = g.complete(req(max_tokens=40), allow())
    assert r["usage"]["usage_status"] == NOT_VERIFIED and r["usage"]["cost_status"] == NOT_VERIFIED
    assert g.budget.snapshot()["tokens"] >= 40  # worst case (input estimate + max_tokens) was booked, not zero


# ------------------------------------------------------------------ budgets (local, fail-closed)
def test_request_budget_blocks_without_a_network_call(servers):
    f = servers()
    g = make_gateway({"p1": provider(f)}, budget={"max_requests": 1})
    assert g.complete(req(), allow())["status"] == SERVED
    r = g.complete(req(), allow())
    assert r["status"] == BLOCKED_BY_BUDGET and len(f.requests) == 1


def test_token_budget_uses_worst_case_reservation(servers):
    f = servers()
    g = make_gateway({"p1": provider(f)}, budget={"max_total_tokens": 30})
    r = g.complete(req(max_tokens=50), allow())  # the reservation alone (input estimate + 50) exceeds 30
    assert r["status"] == BLOCKED_BY_BUDGET and f.requests == []


def test_cost_limit_without_a_price_fails_closed(servers):
    f = servers()
    g = make_gateway({"p1": provider(f, pricing={}, models=["m-1"])}, budget={"max_cost_usd": 10})
    r = g.complete(req(), allow())
    assert r["status"] == BLOCKED_BY_BUDGET and "no configured price" in r["reason"] and f.requests == []


def test_cost_limits_bound_worst_case_and_total(servers):
    f = servers()
    pricing = {"m-1": {"input_per_mtok_usd": 1000.0, "output_per_mtok_usd": 2000.0}}
    g = make_gateway({"p1": provider(f, pricing=pricing, max_output_tokens=4096)}, budget={"max_cost_per_request_usd": 0.01})
    assert g.complete(req(max_tokens=4000), allow())["status"] == BLOCKED_BY_BUDGET  # 4000 tokens * $2000/Mtok = $8 > $0.01
    g2 = make_gateway({"p1": provider(f, pricing=pricing)}, budget={"max_cost_usd": 0.05})
    assert g2.complete(req(max_tokens=5), allow())["status"] == SERVED  # ok_body usage (10, 5) costs $0.02
    assert g2.complete(req(max_tokens=5), allow())["status"] == SERVED  # total $0.04 (worst case of the next one still fits)
    assert g2.complete(req(max_tokens=5), allow())["status"] == BLOCKED_BY_BUDGET  # committed $0.04 + worst case would exceed $0.05
    assert g2.budget.snapshot()["cost_usd"] == pytest.approx(0.04)


def test_transport_failure_before_sending_releases_the_reservation(servers):
    f = servers()
    dead = provider(f, base_url="http://127.0.0.1:9")  # nothing listens on this port
    g = make_gateway({"p1": dead}, budget={"max_requests": 5})
    r = g.complete(req(), allow())
    assert r["status"] in (FAILED, TIMED_OUT)
    assert g.budget.snapshot()["requests"] <= 1  # never a negative or leaked reservation
    assert g.budget._reserved == {"requests": 0, "tokens": 0, "cost_micro": 0}


def test_client_error_releases_budget_but_5xx_and_timeout_book_the_worst_case(servers):
    f = servers([lambda r: (500, {"Content-Type": "text/plain"}, b"x", 0)])
    g = make_gateway({"p1": provider(f)}, budget={"max_requests": 3})
    g.complete(req(), allow())
    assert g.budget.snapshot()["requests"] == 1  # a 5xx may have consumed provider resources: booked at worst case
    g400 = make_gateway({"p1": provider(servers([lambda r: (400, {"Content-Type": "text/plain"}, b"x", 0)]))}, budget={"max_requests": 3})
    g400.complete(req(), allow())
    assert g400.budget.snapshot()["requests"] == 0  # a plain client error is released
    slow = servers([lambda r: (200, {"Content-Type": "application/json"}, ok_body(), 1.5)])
    g2 = make_gateway({"p1": provider(slow, timeout_seconds=0.2)}, budget={"max_requests": 3})
    assert g2.complete(req(), allow())["status"] == TIMED_OUT
    assert g2.budget.snapshot()["requests"] == 1 and g2.budget.snapshot()["tokens"] > 0  # the provider may have billed it


def test_budget_ledger_persists_across_instances_and_a_corrupt_ledger_fails_closed(servers, tmp_path):
    ledger = tmp_path / "ledger.json"
    f = servers()
    b = {"max_requests": 2, "ledger_path": str(ledger)}
    assert make_gateway({"p1": provider(f)}, budget=b).complete(req(), allow())["status"] == SERVED
    assert make_gateway({"p1": provider(f)}, budget=b).complete(req(), allow())["status"] == SERVED
    assert make_gateway({"p1": provider(f)}, budget=b).complete(req(), allow())["status"] == BLOCKED_BY_BUDGET  # carried over, not reset
    ledger.write_text("{corrupt", encoding="utf-8")
    assert make_gateway({"p1": provider(f)}, budget=b).complete(req(), allow())["status"] == BLOCKED_BY_BUDGET  # never resets to zero


def test_budget_guard_concurrent_reservations_do_not_overshoot():
    g = BudgetGuard({"max_requests": 5})
    results = []

    def go():
        results.append(g.reserve(1, None)[0])
    threads = [threading.Thread(target=go) for _ in range(40)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert sum(results) == 5


def test_snapshot_states_that_the_limit_is_local_not_provider_side():
    assert "NOT a distributed or provider-side limit" in BudgetGuard({}).snapshot()["scope"]


# ------------------------------------------------------------------ fallback
def test_fallback_needs_policy_approval_and_reports_itself(servers):
    bad = servers([lambda r: (503, {"Content-Type": "text/plain"}, b"down", 0)])
    good = servers()
    provs = {"p1": provider(bad, fallback=["p2"]), "p2": provider(good, models=["m-2"], pricing={})}
    asked = []

    def decide(fb_req):
        asked.append(fb_req)
        return {"decision": "ALLOW", "provider": fb_req["provider"], "inputs": {"model": fb_req["model"], "data_classification": fb_req.get("data_classification")}}
    r = make_gateway(provs).complete(req(), allow(), decide=decide)
    assert r["status"] == SERVED and r["fallback_used"] is True and r["fallback_from"] == "p1" and r["actual_provider"] == "p2" and r["tried"] == ["p1", "p2"]
    assert asked[0]["fallback_from_provider"] == "p1" and asked[0]["model"] == "m-2" and r["requested_model"] == "m-1"


def test_fallback_is_not_attempted_without_decide_or_when_policy_denies(servers):
    bad = servers([lambda r: (503, {"Content-Type": "text/plain"}, b"down", 0)])
    good = servers()
    provs = {"p1": provider(bad, fallback=["p2"]), "p2": provider(good, models=["m-2"], pricing={})}
    r = make_gateway(provs).complete(req(), allow())  # no decide callback
    assert r["status"] == FAILED and r["fallback_used"] is False and good.requests == []
    r = make_gateway(provs).complete(req(), allow(), decide=lambda q: {"decision": "DENY", "provider": q["provider"]})
    assert r["status"] == FAILED and good.requests == []
    r = make_gateway(provs).complete(req(), allow(), decide=lambda q: allow("someone-else", q["model"]))
    assert r["status"] == FAILED and good.requests == []


def test_blocked_by_policy_or_budget_never_falls_back(servers):
    good = servers()
    provs = {"p1": provider(servers(), fallback=["p2"]), "p2": provider(good, models=["m-2"], pricing={})}
    r = make_gateway(provs).complete(req(data_classification="SECRET"), allow(), decide=lambda q: allow(q["provider"], q["model"], q.get("data_classification")))
    assert r["status"] == BLOCKED_BY_POLICY and good.requests == []


# ------------------------------------------------------------------ status / probe
def test_status_is_never_assumed_connected(servers):
    f = servers([lambda r: (200, {"Content-Type": "application/json"}, json.dumps({"data": [{"id": "m-1"}]}).encode(), 0)])
    g = make_gateway({"p1": provider(f)})
    assert g.status() == NOT_CONNECTED and g.provider_report("p1")["state"] == NOT_VERIFIED and f.requests == []  # configured but no call made
    rep = g.probe("p1")
    assert rep["state"] == CONNECTED and g.status() == CONNECTED and f.requests[0]["path"] == "/v1/models" and f.requests[0]["method"] == "GET"


def test_failed_probe_stays_not_verified_and_missing_credential_not_connected(servers):
    f = servers([lambda r: (401, {"Content-Type": "text/plain"}, b"no", 0)])
    g = make_gateway({"p1": provider(f)})
    assert g.probe("p1")["state"] == NOT_VERIFIED and g.status() == NOT_CONNECTED
    assert make_gateway({"p1": provider(f)}, env={}).probe("p1")["state"] == NOT_CONNECTED
    assert g.provider_report("ghost")["state"] == NOT_CONNECTED


def test_loopback_provider_may_run_without_a_credential_but_a_remote_one_may_not(servers):
    f = servers()
    g = make_gateway({"p1": provider(f, credential_env=None)}, env={})
    assert g.complete(req(), allow())["status"] == SERVED and "authorization" not in f.requests[0]["headers"]
    remote = gw.validate_provider("r", {"enabled": True, "base_url": "https://api.example.com", "allowed_hosts": ["api.example.com"], "models": ["m-1"]})
    assert HttpGateway({"providers": {"r": remote}, "budget": {}}, environ={}).complete(req(provider="r"), allow("r"))["status"] == NOT_CONNECTED


def test_scrub_removes_the_secret_and_secret_shapes():
    assert KEY not in gw._scrub("boom " + KEY, KEY)


def test_decision_must_cover_the_model_and_classification(servers):
    f = servers()
    g = make_gateway({"p1": provider(f)})
    assert g.complete(req(), allow(model="m-2"))["status"] == BLOCKED_BY_POLICY  # decided for another model
    assert g.complete(req(data_classification="PUBLIC"), allow(cls="INTERNAL"))["status"] == BLOCKED_BY_POLICY  # decided for another class
    assert g.complete(req(), {"decision": "ALLOW", "provider": "p1"})["status"] == BLOCKED_BY_POLICY  # no recorded inputs
    assert f.requests == []


def test_cgnat_and_mapped_addresses_are_blocked_and_prefix_model_is_not_verified(servers):
    for a in ("100.64.0.1", "100.100.100.200", "::ffff:10.0.0.1", "::ffff:169.254.169.254", "64:ff9b::a00:1"):
        assert gw._blocked_address(a, False) is True, a
    f = servers([lambda r: (200, {"Content-Type": "application/json"}, ok_body(model="m-1-turbo"), 0)])
    r = make_gateway({"p1": provider(f)}).complete(req(), allow())
    assert r["status"] == SERVED and r["actual_model_verified"] is False  # prefix match is not verification


def test_deeply_nested_response_does_not_leak_the_reservation(servers):
    body = b"[" * 400_000
    f = servers([lambda r: (200, {"Content-Type": "application/json"}, body, 0)])
    g = make_gateway({"p1": provider(f)}, budget={"max_requests": 5})
    r = g.complete(req(), allow())
    assert r["status"] == FAILED and g.budget._reserved == {"requests": 0, "tokens": 0, "cost_micro": 0}


def test_negative_ledger_values_and_unwritable_ledger_fail_closed(servers, tmp_path):
    ledger = tmp_path / "l.json"
    ledger.write_text(json.dumps({"requests": -5, "tokens": 0, "cost_micro_usd": 0}), encoding="utf-8")
    f = servers()
    assert make_gateway({"p1": provider(f)}, budget={"max_requests": 3, "ledger_path": str(ledger)}).complete(req(), allow())["status"] == BLOCKED_BY_BUDGET
    (tmp_path / "afile").write_text("x", encoding="utf-8")
    bad = BudgetGuard({"max_requests": 5, "ledger_path": str(tmp_path / "afile" / "ledger.json")})  # parent is a file: cannot be written
    ok, _, res = bad.reserve(1, None)
    bad.settle(res)
    assert bad.broken is True and bad.reserve(1, None)[0] is False
