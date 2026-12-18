from sqlalchemy.orm import Session

from invoice_eval.experiments import comparison, dataset, enqueue
from invoice_eval.report import decision_record
from invoice_eval.seed_demo import seed
from invoice_eval.storage import Base, Job, connect


def test_decision_record_counts_missing_and_avoids_private_metadata():
    engine = connect("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    seed(engine)
    with Session(engine) as session:
        job = session.get(Job, "demo-v1")
        job.remote_ids = {"private": "hidden-id"}
        rows = comparison(session, job)
        text = decision_record(job, rows, "Split deliveries")
        assert "| Would skip review | 1/6 | 16.7% | B |" in text
        assert "| Cleared by mistake | 0/1 | 0.0% | None |" in text
        assert "| Agent recommendation | 5/6 | 6/6 | 1 | 0 | 0 | 5 | 0 |" in text
        assert "\u2014" not in text
        assert "hidden-id" not in text
        assert "Rate unavailable" in decision_record(job, rows, "Review everything")
        queued = enqueue(session, "unstarted", "pair", dataset(session, "pair"))
        text = decision_record(queued, comparison(session, queued), "All deliveries")
        assert "Block release" in text
        assert "Missing comparisons · A, B" in text
