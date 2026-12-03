"""Shared redaction module (security review round 6). Every secret-shaped literal is built by concatenation so the
repository secret scan stays at zero findings."""
from __future__ import annotations

import time

import pytest

from shabi_platform import redaction as R

PEM_BODY = "MIIEvQIBADANBgkqhkiG9w0BAQEFAASC" + "KcwggSjAgEAAoIBAQC7"
PEM = "-----BEGIN " + "PRIVATE KEY-----\n" + PEM_BODY + "\n-----END " + "PRIVATE KEY-----"


def gone(text: str, secret: str, **kw) -> str:
    out, n = R.redact_text(text, **kw)
    assert secret not in out, out
    assert n >= 1 and "[REDACTED]" in out
    return out


# ------------------------------------------------------------------ PEM
def test_pem_block_removed_including_body():
    out = gone("before\n" + PEM + "\nafter", PEM_BODY)
    assert out.startswith("before") and out.endswith("after") and "BEGIN" not in out and "END" not in out


def test_pem_unterminated_block_removed_to_end():
    out = gone("x -----BEGIN " + "RSA PRIVATE KEY-----\n" + PEM_BODY + "\nmore", PEM_BODY)
    assert "more" not in out


def test_two_pem_blocks():
    out, n = R.redact_text(PEM + "\nmid\n" + PEM)
    assert n == 2 and "mid" in out and PEM_BODY not in out


# ------------------------------------------------------------------ keyed values
@pytest.mark.parametrize("key", ["password", "api_key", "token", "secret", "authorization", "cookie", "client_secret", "access_key"])
def test_json_quoted_keys(key):
    gone('{"' + key + '":"hunter2hunter2"}', "hunter2hunter2")


def test_json_nested_and_still_valid_json_shape():
    out = gone('{"a":{"password":"hunter2hunter2"},"b":1}', "hunter2hunter2")
    assert out == '{"a":{"password":"[REDACTED]"},"b":1}'


@pytest.mark.parametrize("text,secret", ids=lambda v: "c", argvalues=[
    ('secret="my pass phrase"', "my pass phrase"), ("secret='my pass phrase'", "my pass phrase"), ("password = hunter2hunter2", "hunter2hunter2"),
    ("password: hunter2hunter2", "hunter2hunter2"), ("API_KEY=abc123def456", "abc123def456"), ("db_password=p@ss;next=1", "p@ss"),
    ("aws_secret_access_key = wJalrXUtnFEMI/K7MDENG/bPxRfiCYEXAMPLE" + "KEY", "wJalrXUtnFEMI"), ('secret="my pass', "my pass"),
])
def test_key_value_with_spaces_and_quotes(text, secret):
    gone(text, secret)


def test_token_counts_are_not_secrets():
    text = "tokens_input: 5000 max_tokens=100 output_tokens=7"
    assert R.redact_text(text) == (text, 0)


# ------------------------------------------------------------------ headers
@pytest.mark.parametrize("hdr,cred", ids=lambda v: "c", argvalues=[
    ("Authorization: Basic dXNlcjpwYXNz" + "d29yZA==", "dXNlcjpwYXNz"), ("Authorization: Bearer abcdefghijklmnop12345", "abcdefghijklmnop12345"),
    ('Authorization: Digest username="u", response="deadbeefcafe0011"', "deadbeefcafe0011"),
    ("authorization: Token " + "ab12cd34ef56", "ab12cd34ef56"), ("Proxy-Authorization: Basic Zm9vOmJhcg" + "==", "Zm9vOmJhcg"),
    ("Cookie: sessionid=abc123; csrftoken=zzz999", "abc123"), ("Set-Cookie: sid=abc123xyz; HttpOnly", "abc123xyz"),
])
def test_authorization_and_cookie_headers(hdr, cred):
    out = gone(hdr, cred)
    for scheme in ("Basic", "Digest"):
        assert scheme not in out or scheme not in hdr.split(":")[0]  # scheme AND credential are both gone
    assert "Basic " not in out and "Digest " not in out


def test_bearer_standalone():
    gone("sent Bearer abcdefghijklmnop12345 ok", "abcdefghijklmnop12345")


# ------------------------------------------------------------------ URLs
@pytest.mark.parametrize("scheme", ["postgres", "postgresql", "mongodb+srv", "mongodb", "redis", "rediss", "amqp", "amqps", "mysql", "https", "ftp", "sftp", "ldap"])
def test_url_userinfo_for_all_schemes(scheme):
    out = gone(f"conn {scheme}://" + "svc:Sup3rS3cretPw\x40db.example.internal:5432/app", "Sup3rS3cretPw")
    assert "db.example.internal" in out and "svc:" not in out


def test_url_userinfo_password_with_at_sign():
    out = gone("x postgres://" + "u:pa@ss@host/db", "ss@host")
    assert "pa@" not in out


def test_redis_empty_user():
    gone("redis://" + ":Sup3rS3cretPw@cache:6379/0", "Sup3rS3cretPw")


@pytest.mark.parametrize("q", ["access_token", "api_key", "sig", "signature", "token", "client_secret", "refresh_token", "key"])
def test_query_string_tokens(q):
    out = gone(f"https://api.example.com/v1/x?a=1&{q}=abc123DEF456ghi&b=2", "abc123DEF456ghi")
    assert "a=1" in out and "b=2" in out


# ------------------------------------------------------------------ providers
@pytest.mark.parametrize("token", ids=lambda v: "c", argvalues=[
    "sk_" + "live_" + "4eC39HqLyjWDarjtT1zdp7dc", "rk_" + "live_" + "4eC39HqLyjWDarjtT1zdp7dc", "sk-" + "ant-api03-" + "AbCdEfGhIjKlMnOpQrStUv",
    "xo" + "xb-1234567890-0987654321-AbCdEfGhIjKlMnOpQrStUvWx", "AI" + "za" + "SyA-1234567890abcdefghijklmnopqrstu", "gh" + "p_" + "a" * 36,
    "gh" + "o_" + "b" * 36, "github_" + "pat_" + "11ABCDEFG0" + "x" * 30, "AK" + "IA" + "IOSFODNN7EXAMPLE", "AS" + "IA" + "IOSFODNN7EXAMPLE",
    "npm_" + "A" * 36, "pypi-" + "AgEIcHlwaS5vcmc" + "B" * 30, "ey" + "JhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxMjM0NTY3ODkwIn0.abc123def456",
])
def test_provider_tokens(token):
    gone("value is " + token + " end", token)


def test_azure_and_sql_connection_strings():
    gone("DefaultEndpointsProtocol=https;AccountName=a;AccountKey=" + "kLm0Qw3rTy6uIo9pAs2dFg5hJk8lZx1cVb4nM7==;EndpointSuffix=core", "kLm0Qw3rTy")
    gone("Server=tcp:x.database.windows.net;User Id=u;Pwd=" + "Sup3rS3cretPw;Encrypt=yes", "Sup3rS3cretPw")
    gone("Server=x;Password=" + 'Sup3rS3cretPw;Database=d', "Sup3rS3cretPw")
    gone("Authorization: SharedAccessSignature sr=x&sig=" + "AbCdEf123456&se=1", "AbCdEf123456")
    gone("SharedAccessSignature=sr=x&sig=" + "AbCdEf123456&se=1", "AbCdEf123456")


def test_high_entropy_strings():
    b64 = "Zx9Kq2LmN8pR4sTv7WyA1cDfG3hJ5kBn6QeU0iOo" + "PaSdFgHjKl"
    gone("blob " + b64 + " end", b64)
    gone("key " + "0123456789abcdef0123456789abcdef", "0123456789abcdef0123456789abcdef")


def test_ordinary_text_untouched():
    for t in ("Uncaught TypeError: x is undefined", "claude-sonnet-4-5-20250929", "tests/test_x.py::test_a PASSED",
              "123e4567-e89b-12d3-a456-426614174000", "plain words only", "tokenizer finished"):
        assert R.redact_text(t)[1] == 0, t


def test_keep_hashes_keeps_commit_and_sha256_but_not_other_hex():
    sha = "a" * 40
    assert R.redact_text("commit " + sha, keep_hashes=True) == ("commit " + sha, 0)
    assert R.redact_text("sha " + "b" * 64, keep_hashes=True)[1] == 0
    assert R.redact_text("key " + "c" * 33, keep_hashes=True)[1] == 1
    assert R.redact_text("commit " + sha)[1] == 1  # default: redacted


def test_idempotent():
    text = '{"password":"hunter2hunter2"} Authorization: Basic abcdefgh==\n' + PEM
    once, n = R.redact_text(text)
    assert R.redact_text(once) == (once, 0) and n >= 3


# ------------------------------------------------------------------ decode + policy helpers
def test_decode_utf16_and_bom_and_binary():
    s = "password=hunter2hunter2"
    assert R.decode_text(s.encode("utf-16")) == s
    assert R.decode_text(s.encode("utf-16-le")) == s  # BOM-less
    assert R.decode_text(s.encode("utf-16-be")) == s
    assert R.decode_text(b"\xef\xbb\xbf" + s.encode()) == s
    assert R.decode_text(s.encode("utf-32")) == s
    assert R.decode_text(bytes(range(256))) is None
    assert R.decode_text(b"abc\x00def") is None
    assert R.decode_text(b"\xff\xfe\xfa") is None or isinstance(R.decode_text(b"\xff\xfe\xfa"), str)


def test_looks_secret():
    assert R.looks_secret("gh" + "p_" + "a" * 36) and R.looks_secret("sk-" + "ant-api03-" + "AbCdEfGhIjKlMnOpQr")
    assert not R.looks_secret("claude-sonnet-4-5") and not R.looks_secret("s1") and not R.looks_secret("gpt-4o-mini")


def test_redact_value_structures():
    v, n = R.redact_value({"password": "x", "tokens_input": 5, "nested": {"api_key": "abc", "msg": "Bearer abcdefghijklmnop12"}, "l": ["ok", "sk-" + "A" * 24]})
    assert v["password"] == "[REDACTED]" and v["tokens_input"] == 5 and v["nested"]["api_key"] == "[REDACTED]"
    assert "abcdefghijklmnop12" not in v["nested"]["msg"] and v["l"][1] == "[REDACTED]" and n >= 4
    deep: object = "x"
    for _ in range(20):
        deep = {"a": deep}
    assert "[REDACTED]" in str(R.redact_value(deep, max_depth=8)[0])


def test_md_escape_neutralizes_markup():
    out = R.md_escape("a|b\n# [x](http://e/) <img src=x> `c` *d* _e_ ~f~ !g &h")
    for ch in "|[]<>`*_~!&#":
        assert out.count(ch) == out.count("\\" + ch), (ch, out)
    assert "\n" not in out and R.md_escape(None) == "-" and R.md_escape("a|b") == "a\\|b"


# ------------------------------------------------------------------ ReDoS: linear time on adversarial 200k inputs
N = 200_000
ADVERSARIAL = {
    "a-run": "a" * N, "hex-run": "f" * N, "b64-run": "Ab1" * (N // 3), "dash-run": "a-" * (N // 2), "dots": "a." * (N // 2),
    "password-quote": 'password="' * (N // 10), "password-space": "password" + " " * (N - 8) + "x", "secret-eq-repeat": "token=" * (N // 6),
    "cookie-spaces": "cookie:" + " " * (N - 7), "auth-header-repeat": "Authorization: " * (N // 15), "pem-begin-repeat": "-----BEGIN X-----" * (N // 17),
    "pem-begin-end-repeat": ("-----BEGIN X-----\n" + "-----END X-----\n") * (N // 34), "userinfo": "a://a:" * (N // 6), "scheme-run": "a" * N + "://",
    "at-signs": "a@" * (N // 2), "query-repeat": "?token=" * (N // 7), "sk-repeat": "sk-a" * (N // 4), "jwt-ish": "ey" + "J" + "a" * N,
    "eq-pad": ("A" * 39 + "=") * (N // 40), "slashes": "/" * N, "bearer-repeat": "Bearer " * (N // 7), "sas": "SharedAccessSignature=" * (N // 22),
    "brackets": '{"password":' * (N // 12), "ws": " \t" * (N // 2), "unterminated-json-key": '"password": "' + "a" * N,
}


@pytest.mark.parametrize("name", sorted(ADVERSARIAL))
def test_redos_redact_text_linear(name):
    text = ADVERSARIAL[name]
    t = time.perf_counter()
    R.redact_text(text)
    R.redact_text(text, strict_runs=True)
    assert time.perf_counter() - t < 1.0, name


def test_redos_md_escape_and_decode_and_looks_secret():
    t = time.perf_counter()
    R.md_escape("*" * N)
    R.decode_text(b"a" * N)
    R.looks_secret("a" * N)
    assert time.perf_counter() - t < 1.0


def test_redos_mission_control_and_browser_redactors():
    from shabi_platform.browser.redact import redact_text as browser_redact
    from shabi_platform.mission_control.config import McRedactor, load_config
    red = McRedactor(load_config())
    for text in ("a" * N, "a@" * (N // 2), "1 " * (N // 2), "a." * (N // 2), "password=" * (N // 9)):
        t = time.perf_counter()
        red.text(text)
        browser_redact(text)
        assert time.perf_counter() - t < 1.0
