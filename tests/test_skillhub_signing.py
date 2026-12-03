"""P1-E-10: real detached Ed25519 verification for third-party skills (valid / invalid / unsigned / tampered / untrusted signer),
and P1-E-02: the local conformance validator plus the honestly-recorded NOT_VERIFIED external reference validator."""
from __future__ import annotations

import base64
import json
import random

import pytest
import yaml

from shabi_platform import skillhub_convert as conv
from shabi_platform import skillhub_signing as sg
from shabi_platform import skillhub_store as hs
from shabi_platform.registry import load_bundle, platform_root
from shabi_platform.skillhub_store import PENDING, REJECTED, HubStore

META = {"repo": "https://example.invalid/skills", "ref": "main", "commit_sha": "abc1234def"}
VOCAB = "apricot badger cactus dolphin eucalyptus falcon gecko heron iguana jackal kiwi lemur mango narwhal otter pelican".split()


@pytest.fixture(scope="module")
def bundle():
    return load_bundle(platform_root())


@pytest.fixture
def store(tmp_path, bundle):
    return HubStore(tmp_path / "hub", bundle=bundle)


def skill(tmp_path, name="signed-demo", body="Documents the routine for review."):
    d = tmp_path / "src" / name
    d.mkdir(parents=True, exist_ok=True)
    desc = "Handles " + " ".join(random.Random(name).sample(VOCAB, 8)) + " tasks"
    (d / "SKILL.md").write_text(f"---\nname: {name}\ndescription: {desc}\nlicense: MIT\n---\n# {name}\n\n## Purpose\n{body}\n", encoding="utf-8")
    return d


def sigfile(tmp_path, priv, key_id, digest, name="sig.json", mutate=None):
    doc = sg.make_signature_doc(priv, key_id, digest)
    if mutate:
        mutate(doc)
    p = tmp_path / name
    p.write_text(json.dumps(doc), encoding="utf-8")
    return p


@pytest.fixture
def keys():
    priv, pub = sg.generate_keypair()
    other, _ = sg.generate_keypair()
    return {"priv": priv, "pub": pub, "other": other, "trust": [{"key_id": "pub1", "alg": "ed25519", "public_key": pub}]}


def digest(path):
    return hs.tree_digest(path)


# ---------------------------------------------------------------- pure verification

def test_valid_signature_is_verified_and_trusted(tmp_path, keys):
    d = skill(tmp_path)
    res = sg.verify_signature_file(digest(d), sigfile(tmp_path, keys["priv"], "pub1", digest(d)), keys["trust"])
    assert res["status"] == sg.VERIFIED and res["verified"] and res["trusted"] and res["key_id"] == "pub1"


def test_unsigned_is_untrusted(tmp_path, keys):
    res = sg.verify_signature_file(digest(skill(tmp_path)), None, keys["trust"])
    assert res["status"] == sg.UNSIGNED and not res["trusted"] and not res["verified"]


def test_signature_by_wrong_key_is_invalid(tmp_path, keys):
    d = skill(tmp_path)
    res = sg.verify_signature_file(digest(d), sigfile(tmp_path, keys["other"], "pub1", digest(d)), keys["trust"])
    assert res["status"] == sg.INVALID and not res["trusted"]


def test_tampered_content_after_signing_is_detected(tmp_path, keys):
    d = skill(tmp_path)
    sig = sigfile(tmp_path, keys["priv"], "pub1", digest(d))
    (d / "SKILL.md").write_text((d / "SKILL.md").read_text(encoding="utf-8") + "\nextra line\n", encoding="utf-8")
    res = sg.verify_signature_file(digest(d), sig, keys["trust"])
    assert res["status"] == sg.TAMPERED and not res["trusted"]


def test_forged_signature_bytes_do_not_verify(tmp_path, keys):
    d = skill(tmp_path)
    forged = sigfile(tmp_path, keys["other"], "pub1", digest(d), mutate=lambda doc: doc.update(signature=base64.b64encode(b"\0" * 64).decode()))
    assert sg.verify_signature_file(digest(d), forged, keys["trust"])["status"] == sg.INVALID


def test_unpinned_signer_is_untrusted_even_if_the_math_is_right(tmp_path, keys):
    d = skill(tmp_path)
    res = sg.verify_signature_file(digest(d), sigfile(tmp_path, keys["priv"], "somebody-else", digest(d)), keys["trust"])
    assert res["status"] == sg.UNTRUSTED_SIGNER and not res["trusted"]
    assert sg.verify_signature_file(digest(d), sigfile(tmp_path, keys["priv"], "pub1", digest(d), name="s2.json"), [])["status"] == sg.UNTRUSTED_SIGNER


@pytest.mark.parametrize("mut", [
    lambda d: d.update(alg="hmac-sha256"), lambda d: d.update(schema="other/1"), lambda d: d.pop("signature"),
    lambda d: d.update(signature="not base64!!"), lambda d: d.update(tree_sha256="XYZ"), lambda d: d.update(key_id="bad key id"),
    lambda d: d.update(signature=d["signature"][:-4]),
])
def test_malformed_signature_documents_are_invalid(tmp_path, keys, mut):
    d = skill(tmp_path)
    assert sg.verify_signature_file(digest(d), sigfile(tmp_path, keys["priv"], "pub1", digest(d), mutate=mut), keys["trust"])["status"] == sg.INVALID


def test_missing_oversized_or_non_json_signature_files(tmp_path, keys):
    d = skill(tmp_path)
    assert sg.verify_signature_file(digest(d), tmp_path / "nope.json", keys["trust"])["status"] == sg.INVALID
    big = tmp_path / "big.json"
    big.write_text("x" * 10000, encoding="utf-8")
    assert sg.verify_signature_file(digest(d), big, keys["trust"])["status"] == sg.INVALID
    junk = tmp_path / "junk.json"
    junk.write_text("not json", encoding="utf-8")
    assert sg.verify_signature_file(digest(d), junk, keys["trust"])["status"] == sg.INVALID


def test_trust_store_problems_are_reported_not_trusted():
    store, problems = sg.normalize_trust_store([{"key_id": "a", "public_key": "AAAA"}, {"key_id": "b c", "public_key": "x"}, {"key_id": "d", "alg": "rsa", "public_key": "x"}])
    assert store == {} and len(problems) == 3


# ---------------------------------------------------------------- store integration

def test_import_with_valid_signature_records_verified_provenance_but_still_needs_approval(tmp_path, store, keys):
    d = skill(tmp_path)
    res = store.import_skill(d, META, actor="importer1", signature=sigfile(tmp_path, keys["priv"], "pub1", digest(d)), trusted_signers=keys["trust"])
    assert res["status"] == PENDING and res["signature"]["status"] == sg.VERIFIED and res["enabled"] is False
    prov = store._load()["skills"]["signed-demo"]["versions"][res["version"]]["provenance"]
    assert prov["signature"] == "ed25519:VERIFIED:pub1" and prov["trusted"] is True and prov["level"] == "signature-verified"


def test_import_unsigned_stays_untrusted(tmp_path, store, keys):
    res = store.import_skill(skill(tmp_path, "plain-demo"), META, actor="importer1", trusted_signers=keys["trust"])
    prov = store._load()["skills"]["plain-demo"]["versions"][res["version"]]["provenance"]
    assert res["signature"]["status"] == sg.UNSIGNED and prov["trusted"] is False and prov["signature"] == "unsigned/unverified"
    assert prov["level"] == "declared-by-importer-unverified" and res["status"] == PENDING and res["enabled"] is False


def test_import_with_untrusted_signer_stays_untrusted(tmp_path, store, keys):
    d = skill(tmp_path, "untrusted-demo")
    res = store.import_skill(d, META, actor="importer1", signature=sigfile(tmp_path, keys["priv"], "stranger", digest(d)), trusted_signers=keys["trust"])
    prov = store._load()["skills"]["untrusted-demo"]["versions"][res["version"]]["provenance"]
    assert prov["trusted"] is False and prov["signatureCheck"]["status"] == sg.UNTRUSTED_SIGNER


def test_default_trust_store_is_empty_so_nothing_is_trusted_by_default(tmp_path, store, keys):
    d = skill(tmp_path, "default-demo")
    res = store.import_skill(d, META, actor="importer1", signature=sigfile(tmp_path, keys["priv"], "pub1", digest(d)))
    assert res["signature"]["status"] == sg.UNTRUSTED_SIGNER and store.config["signing"]["trusted_signers"] == []


@pytest.mark.parametrize("case", ["tampered", "invalid"])
def test_import_with_bad_signature_is_rejected_not_downgraded(tmp_path, store, keys, case):
    d = skill(tmp_path, "bad-demo")
    sig = sigfile(tmp_path, keys["priv"] if case == "tampered" else keys["other"], "pub1", digest(d))
    if case == "tampered":
        (d / "SKILL.md").write_text((d / "SKILL.md").read_text(encoding="utf-8") + "\nedited\n", encoding="utf-8")
    res = store.import_skill(d, META, actor="importer1", signature=sig, trusted_signers=keys["trust"])
    assert res["status"] == REJECTED and res["ok"] is False and res["copied"] is False
    assert res["reasons"][0]["code"] == "signature_" + case
    assert "bad-demo" not in store._load()["skills"]


def test_hub_config_rejects_malformed_trust_store(tmp_path):
    root = tmp_path / "root"
    (root / "config").mkdir(parents=True)
    cfg = yaml.safe_load((platform_root() / "config" / "skillhub.yaml").read_text(encoding="utf-8"))
    cfg["signing"] = {"trusted_signers": [{"key_id": "k", "public_key": "short"}]}
    (root / "config" / "skillhub.yaml").write_text(yaml.safe_dump(cfg), encoding="utf-8")
    with pytest.raises(hs.HubError):
        hs.load_hub_config(root)


# ---------------------------------------------------------------- P1-E-02: local conformance + external validator status

def _spec_skill(tmp_path, dirname, name, desc="Formats release notes.", extra=""):
    d = tmp_path / dirname
    d.mkdir(parents=True, exist_ok=True)
    (d / "SKILL.md").write_text(f"---\nname: {name}\ndescription: {desc}\n{extra}---\n\n# x\n", encoding="utf-8")
    return d


CONFORMANCE = [  # (dirname, name, description, extra frontmatter, expected valid): rules from the recorded agentskills specification
    ("ok-one", "ok-one", "Does a thing.", "", True),
    ("a", "a", "Does a thing.", "", True),
    ("x" * 64, "x" * 64, "Does a thing.", "", True),
    ("Upper", "Upper", "Does a thing.", "", False),
    ("x" * 65, "x" * 65, "Does a thing.", "", False),
    ("-lead", "-lead", "Does a thing.", "", False),
    ("trail-", "trail-", "Does a thing.", "", False),
    ("dou--ble", "dou--ble", "Does a thing.", "", False),
    ("under_score", "under_score", "Does a thing.", "", False),
    ("dir-name", "other-name", "Does a thing.", "", False),
    ("ok-desc", "ok-desc", "d" * 1024, "", True),
    ("long-desc", "long-desc", "d" * 1025, "", False),
    ("ok-compat", "ok-compat", "Does a thing.", "compatibility: " + "c" * 500 + "\n", True),
    ("long-compat", "long-compat", "Does a thing.", "compatibility: " + "c" * 501 + "\n", False),
    ("bad-meta", "bad-meta", "Does a thing.", "metadata:\n  count: [1, 2]\n", False),
    ("ok-meta", "ok-meta", "Does a thing.", "metadata:\n  owner: team\n", True),
    ("bad-tools", "bad-tools", "Does a thing.", "allowed-tools: [a, b]\n", False),
    ("ok-tools", "ok-tools", "Does a thing.", "allowed-tools: Read Grep\n", True),
]


@pytest.mark.parametrize("dirname,name,desc,extra,expected", CONFORMANCE, ids=[c[0][:24] + str(i) for i, c in enumerate(CONFORMANCE)])
def test_local_validator_conformance_corpus(tmp_path, dirname, name, desc, extra, expected):
    res = conv.validate_agent_skill(_spec_skill(tmp_path, dirname, name, desc, extra))
    assert res["valid"] is expected, res["errors"]


def test_local_validator_rejects_missing_description_and_missing_skill_md(tmp_path):
    d = tmp_path / "no-desc"
    d.mkdir()
    (d / "SKILL.md").write_text("---\nname: no-desc\n---\n# x\n", encoding="utf-8")
    assert not conv.validate_agent_skill(d)["valid"]
    e = tmp_path / "empty"
    e.mkdir()
    assert not conv.validate_agent_skill(e)["valid"]


def test_reference_validator_is_recorded_not_verified_with_exact_command(tmp_path):
    res = conv.validate_agent_skill(_spec_skill(tmp_path, "ref-demo", "ref-demo"))
    ref = res["reference_validator"]
    assert ref["status"] == "NOT_VERIFIED" and ref["command"] == "skills-ref validate <skill-directory>"
    assert res["validator"] == "local-conformance" and res["valid"] is True
    assert conv.reference_validator_status()["status"] == "NOT_VERIFIED"  # never upgraded by the platform itself
