"""Test isolation: HMAC keys for sandbox markers / run files / provider verification live in a
throw-away directory, never in the real per-user key directory."""
import pytest


@pytest.fixture(autouse=True)
def _fake_branch_protection(request, monkeypatch):
    """Release-gate tests concern the other criteria: by default the branch-protection seam answers PROTECTED from a fake (no gh, no
    network). Tests that exercise the criterion pass their own provider or use the ``real_branch_protection`` marker."""
    if request.node.get_closest_marker("real_branch_protection"):
        return
    from shabi_platform import branch_protection as bp
    from shabi_platform import release_gate as rg

    class _Protected(bp.Provider):
        def fetch(self, owner, repo, branch):
            return {"status": "OK", "data": {
                "required_pull_request_reviews": {"required_approving_review_count": 1, "dismiss_stale_reviews": True},
                "required_status_checks": {"contexts": ["ci"], "strict": True}, "enforce_admins": {"enabled": True},
                "allow_force_pushes": {"enabled": False}, "allow_deletions": {"enabled": False},
                "required_conversation_resolution": {"enabled": True}}}

    monkeypatch.setattr(rg, "default_branch_protection_provider", lambda: _Protected())
    monkeypatch.setattr(bp, "detect_repo", lambda root: "example-org/example-repo")


@pytest.fixture(autouse=True, scope="session")
def _isolated_key_dir(tmp_path_factory):
    import os
    d = tmp_path_factory.mktemp("shabi-keys")
    old = os.environ.get("SHABI_KEY_DIR")
    os.environ["SHABI_KEY_DIR"] = str(d)
    yield
    if old is None:
        os.environ.pop("SHABI_KEY_DIR", None)
    else:
        os.environ["SHABI_KEY_DIR"] = old


@pytest.fixture(autouse=True)
def _isolated_mission_control_home(tmp_path_factory, monkeypatch):
    """`shabi run --execute` auto-emits Mission Control events (P1-L-02); no test may write to the real per-user home."""
    if "SHABI_MC_HOME" not in __import__("os").environ:
        monkeypatch.setenv("SHABI_MC_HOME", str(tmp_path_factory.mktemp("mc-home")))
