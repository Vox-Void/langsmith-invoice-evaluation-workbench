import time

import pytest
import streamlit as st
from streamlit.testing.v1 import AppTest

from invoice_eval.access import reviewer_alias
from invoice_eval.storage import ROOT, uid

PILOT = {"issuer": "https://issuer.example", "reviewers": {"sub-1": "Reviewer 01"}}
CLAIMS = {"iss": PILOT["issuer"], "sub": "sub-1", "exp": 200}


@pytest.mark.parametrize(
    "change",
    [
        {"iss": "https://other.example"},
        {"sub": "unauthorized"},
        {"exp": 99},
        {"exp": None},
        {"exp": 100},
        {"sub": None},
    ],
)
def test_only_the_configured_identity_is_allowed(change):
    assert reviewer_alias(CLAIMS, PILOT, 100) == "Reviewer 01"
    assert reviewer_alias({**CLAIMS, **change}, PILOT, 100) is None


def test_private_pilot_is_closed_before_db_access(monkeypatch):
    monkeypatch.setenv("WORKBENCH_ACCESS", "oidc")
    monkeypatch.setenv("DATABASE_URL", "invalid://never-open-me")
    monkeypatch.setattr(st, "secrets", {})
    app = AppTest.from_file(str(ROOT / "app.py"), default_timeout=10).run()
    assert not app.exception and "setup is incomplete" in app.error[0].value
    assert not app.button


def test_private_pilot_binds_saved_review_to_authenticated_alias(monkeypatch):
    monkeypatch.setenv("WORKBENCH_ACCESS", "oidc")
    monkeypatch.setenv("WORKER_MODE", "external")
    monkeypatch.setenv("LANGSMITH_TRACING", "false")
    folder = ROOT / ".local" / "tests"
    folder.mkdir(parents=True, exist_ok=True)
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{folder.as_posix()}/{uid()}.db")
    auth = dict.fromkeys(
        ["redirect_uri", "cookie_secret", "client_id", "client_secret", "server_metadata_url"], "test"
    )
    monkeypatch.setattr(st, "secrets", {"auth": auth, "pilot": PILOT})
    monkeypatch.setattr(st, "user", {})
    app = AppTest.from_file(str(ROOT / "app.py"), default_timeout=10).run()
    assert [b.label for b in app.button] == ["Sign in"]
    monkeypatch.setattr(st, "user", {**CLAIMS, "is_logged_in": True, "exp": time.time() + 3600})
    app.run()
    assert not app.exception
    app.segmented_control[0].select("correct").run()
    assert all(t.label != "Reviewer alias" for t in app.text_input)
    next(b for b in app.button if b.label == "Save review").click().run()
    assert "Reviewer 01" in app.success[0].value
