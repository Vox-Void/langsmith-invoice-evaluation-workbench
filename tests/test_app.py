"""Exercise real Streamlit widgets with an isolated database and an offline worker."""

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session
from streamlit.testing.v1 import AppTest

from invoice_eval.experiments import process_one
from invoice_eval.storage import ROOT, Job, Review, connect, uid


@pytest.fixture
def app(monkeypatch):
    path = ROOT / ".local" / "tests"
    path.mkdir(exist_ok=True, parents=True)
    url = f"sqlite:///{path.as_posix()}/{uid()}.db"
    monkeypatch.setenv("DATABASE_URL", url)
    monkeypatch.setenv("WORKER_MODE", "external")
    monkeypatch.setenv("WORKBENCH_ACCESS", "local")
    monkeypatch.setenv("LANGSMITH_TRACING", "false")
    monkeypatch.setenv("OPENAI_API_KEY", "")
    at = AppTest.from_file(str(ROOT / "app.py"), default_timeout=15).run()
    assert not at.exception
    return at


def click(app, label):
    next(b for b in app.button if b.label == label).click().run()
    assert not app.exception


def test_correct_promote_and_compare(app):
    app.segmented_control[0].select("correct").run()
    assert not app.exception
    assert app.number_input[0].value == 100
    assert "GR-02" in app.multiselect[0].value
    next(t for t in app.text_input if t.label == "Reviewer alias").set_value("Tester")
    click(app, "Save review")
    assert "Clear check" in app.success[0].value
    click(app, "Add to regression set")
    click(app, "Run evaluation")
    app.selectbox[0].select("regression").run()
    click(app, "Run comparison")
    engine = connect()
    with Session(engine) as s:
        assert s.scalars(select(Review)).one().answer["route"] == "clear_check"
        job = s.scalars(select(Job).where(Job.id != "demo-v1")).one()
        assert job.state == "queued" and len(job.manifest) == 1
        assert job.manifest[0]["case_id"] == "B"
    assert any("Provisional" in w.value for w in app.warning)
    while process_one(engine):
        pass
    app.run()
    assert not app.exception
    assert app.metric[0].value == "100.0%"
    click(app, "Inspect")
    assert any("only GR-01" in c.value for c in app.caption)
    assert any("GR-02" in i.value for i in app.info)


def test_replay_and_drill_down(app):
    click(app, "Run evaluation")
    assert [m.value for m in app.metric] == ["16.7%", "0.0%", "0.0%"]
    app.segmented_control[0].select("Review everything").run()
    assert app.metric[1].value == "Rate unavailable"
    app.button(key="filter_demo-v1_proposalImproved").click().run()
    assert sum(b.label == "Inspect" for b in app.button) == 1
    click(app, "Inspect")
    assert app.selectbox[-1].value == ("B", 1)
    app.segmented_control[0].select("correct").run()
    assert not app.exception
    next(t for t in app.text_input if t.label == "Reviewer alias").set_value("Tester")
    click(app, "Save review")
    click(app, "Add to regression set")
    click(app, "Review queue")
    assert not app.success  # A simulated review leaves the queue unchanged.
