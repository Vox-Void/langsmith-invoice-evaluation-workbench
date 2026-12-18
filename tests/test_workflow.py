"""Exercise transaction boundaries with fresh sessions and an isolated local database."""

from datetime import timedelta
from unittest.mock import Mock

import pytest
from sqlalchemy import event, func, select
from sqlalchemy.orm import Session

from invoice_eval import experiments, reviews
from invoice_eval.experiments import comparison, dataset, enqueue, process_one
from invoice_eval.reviews import StaleReview, promote, retry, submit, sync_one
from invoice_eval.seed_demo import seed
from invoice_eval.storage import (
    Attempt,
    Base,
    Document,
    Feedback,
    Job,
    QueueItem,
    Regression,
    Review,
    Run,
    connect,
    now,
    uid,
)


@pytest.fixture
def db(monkeypatch):
    monkeypatch.setenv("LANGSMITH_TRACING", "false")
    engine = connect("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    seed(engine)
    try:
        yield engine
    finally:
        engine.dispose()


@pytest.fixture
def form(db):
    with Session(db) as session:
        key = session.scalar(select(Document.id).where(Document.case_id == "B"))
        run_id = session.get(QueueItem, key).run_id
        answer = dataset(session, "pair")[1].expected
    return {
        "token": uid(),
        "run_id": run_id,
        "snapshot_id": key,
        "revision": 0,
        "action": "correct",
        "reviewer": "Reviewer 1",
        "preference": "Lead with missing units",
        "rating": 1,
        "answer": answer,
    }


def count(session, model):
    return session.scalar(select(func.count()).select_from(model))


def test_duplicate_submit_stale_reviewer_and_reseed_preserve_the_first_decision(db, form):
    assert submit(db, **form) == submit(db, **form) == form["token"]
    with pytest.raises(StaleReview):
        submit(db, **{**form, "token": uid(), "reviewer": "Reviewer 2", "action": "approve"})
    seed(db)
    with Session(db) as session:
        assert count(session, Document) == count(session, QueueItem) == 6
        assert count(session, Job) == 1
        assert count(session, Attempt) == 12
        assert count(session, Run) == 18
        assert session.get(QueueItem, form["snapshot_id"]).run_id == form["run_id"]
        run = session.get(Run, form["run_id"])
        review = session.scalars(select(Review)).one()
        feedback = session.scalars(select(Feedback)).one()
        assert run.review_revision == review.revision == 1
        assert run.investigation.proposal.route == "hold"
        assert review.answer == form["answer"].model_dump(mode="json")
        assert review.reviewer == form["reviewer"] and review.preference == form["preference"]
        assert review.rating == 1 and review.answer["route"] == "clear_check"
        assert feedback.review_id == review.id and feedback.state == "local"
        assert feedback.payload["score"] == 0 and feedback.target is None
        assert review.reviewer not in str(feedback.payload)
        assert review.preference not in str(feedback.payload)
    assert not sync_one(db, sender=Mock())


def test_outbox_insert_failure_rolls_back_review_and_revision_together(db, form):
    def fail_insert(*_):
        raise RuntimeError("outbox unavailable")

    event.listen(Feedback, "before_insert", fail_insert)
    try:
        with pytest.raises(RuntimeError, match="outbox unavailable"):
            submit(db, **form)
    finally:
        event.remove(Feedback, "before_insert", fail_insert)
    with Session(db) as session:
        assert count(session, Review) == count(session, Feedback) == 0
        assert session.get(Run, form["run_id"]).review_revision == 0
    assert submit(db, **form) == form["token"]


def test_feedback_retry_keeps_uuid_target_and_local_review_during_outage(db, form, monkeypatch):
    target = uid()
    monkeypatch.setattr(reviews.remote, "destination", lambda: "test-workspace")
    with Session(db) as session, session.begin():
        run = session.get(Run, form["run_id"])
        run.remote_id = target
        run.versions = {**run.versions, "trace_destination": "test-workspace"}
    submit(db, **form)
    start = now()
    monkeypatch.setattr(reviews, "now", lambda: start)
    sender = Mock(side_effect=[TimeoutError("acknowledgement lost"), None])
    assert sync_one(db, sender)
    assert not sync_one(db, sender)  # Still in backoff.
    with Session(db) as session:
        feedback = session.scalars(select(Feedback)).one()
        assert feedback.state == "pending" and feedback.attempts == 1
        assert feedback.review_id == session.get(Review, form["token"]).id
        assert sender.call_args.args == (feedback.id, target, feedback.payload)
    monkeypatch.setattr(reviews, "now", lambda: start + timedelta(minutes=5))
    assert sync_one(db, sender)
    assert not sync_one(db, sender)
    assert sender.call_count == 2
    assert sender.call_args_list[0] == sender.call_args_list[1]
    with Session(db) as session:
        feedback = session.scalars(select(Feedback)).one()
        assert feedback.state == "sent" and feedback.attempts == 2


@pytest.mark.parametrize("action", ["escalate", "approve", "correct"])
def test_disputed_and_non_correction_reviews_are_excluded_from_regression(db, form, action):
    token = submit(db, **{**form, "action": action, "disputed": action == "correct"})
    with pytest.raises(ValueError):
        promote(db, token)
    with Session(db) as session:
        review = session.get(Review, token)
        assert review.disputed == (action != "approve")
        if action == "escalate":
            assert review.answer["route"] == "manual_review"
        if action == "approve":
            assert review.answer["route"] == "hold"
        assert dataset(session, "regression") == []


def test_adjudication_is_repeatable_and_a_later_label_cannot_rewrite_a_queued_job(db, form):
    first = submit(db, **form)
    original_id = promote(db, first)
    assert promote(db, first) == original_id
    with Session(db) as session, session.begin():
        cases = dataset(session, "regression")
        assert len(cases) == 1 and cases[0].expected == form["answer"]
        enqueue(session, "old", "regression", cases)
    revised = form["answer"].model_copy(update={"route": "manual_review", "reason": "recheck"})
    second = submit(db, **{**form, "token": uid(), "revision": 1, "answer": revised})
    with pytest.raises(StaleReview):
        promote(db, first)
    assert promote(db, second) != original_id
    with Session(db) as session, session.begin():
        assert count(session, Review) == count(session, Regression) == 2
        assert session.get(Regression, original_id).review_id == first
        cases = dataset(session, "regression")
        assert len(cases) == 1 and cases[0].expected == revised
        new = enqueue(session, "new", "regression", cases)
        old = session.get(Job, "old")
        assert new.dataset != old.dataset
        assert new.manifest[0]["snapshot_id"] == old.manifest[0]["snapshot_id"]
        assert new.manifest[0]["label_hash"] != old.manifest[0]["label_hash"]
        assert old.manifest[0]["expected"] == form["answer"].model_dump(mode="json")
    assert process_one(db, "old") and process_one(db, "old")
    with Session(db) as session:
        (row,) = comparison(session, session.get(Job, "old"))
        assert row.change("all") == "Improved"
        assert session.get(Job, "new").state == "queued"

    # Returning to an earlier answer is a new adjudication. Repeating it is idempotent.
    third = submit(db, **{**form, "token": uid(), "revision": 2})
    restored_id = promote(db, third)
    assert restored_id != original_id and promote(db, third) == restored_id
    fourth = submit(db, **{**form, "token": uid(), "revision": 3})
    assert promote(db, fourth) == restored_id
    with Session(db) as session:
        (restored,) = dataset(session, "regression")
        assert restored.expected == form["answer"]
        assert session.get(Job, "new").manifest[0]["expected"] == revised.model_dump(mode="json")
        assert count(session, Regression) == 3


def test_retry_changes_only_current_attempt_and_retains_history(db, monkeypatch):
    with Session(db) as session:
        key = session.scalar(select(Document.id).where(Document.case_id == "D"))
        prior = session.get(QueueItem, key).run_id
    current = retry(db, key, prior, "candidate")
    assert current != prior
    execute = Mock()
    monkeypatch.setattr(reviews, "execute", execute)
    with pytest.raises(StaleReview):
        retry(db, key, prior, "candidate")
    execute.assert_not_called()
    with Session(db) as session:
        assert count(session, Run) == 19
        assert session.get(QueueItem, key).run_id == current
        for run_id in (prior, current):
            assert session.get(Run, run_id).investigation.final.reason == "receipt_timeout"


def test_retry_rejects_stale_review_revision_and_a_superseded_queue_form(db, form):
    submit(db, **form)
    key, run_id = form["snapshot_id"], form["run_id"]
    with pytest.raises(StaleReview):
        retry(db, key, run_id, "candidate", revision=0)
    current = retry(db, key, run_id, "candidate", revision=1)
    with pytest.raises(StaleReview):
        submit(db, **{**form, "token": uid(), "revision": 1, "action": "approve"})
    with Session(db) as session:
        assert session.get(Run, run_id).review_revision == 1
        assert session.get(QueueItem, key).run_id == current
        assert count(session, Review) == count(session, Feedback) == 1
        experiment = session.scalar(
            select(Attempt).where(Attempt.snapshot_id == key, Attempt.version == "baseline")
        )
        experiment_id = experiment.run_id
    # The historical experiment remains reviewable independently of the queue.
    token = uid()
    assert submit(db, **{**form, "token": token, "run_id": experiment_id}) == token


def test_worker_restart_reclaims_only_expired_attempts_and_preserves_results(db):
    with Session(db) as session, session.begin():
        cases = dataset(session, "pair")
        enqueue(session, "pair", "pair", cases)
        enqueue(session, "pair", "pair", cases)
    with Session(db) as session:
        job = session.get(Job, "pair")
        assert job.state == "queued"
        assert [p.change("all") for p in comparison(session, job)] == ["Incomplete"] * 2

    # Simulate a process exit after the lease transaction has committed.
    attempt_id, abandoned, *_ = experiments._claim(db, "pair", allow_trace=False)
    for _ in range(3):
        assert process_one(db, "pair")
    assert not process_one(db, "pair")
    with Session(db) as session, session.begin():
        assert session.get(Job, "pair").state == "running"
        session.get(Attempt, attempt_id).lease_until = now() - timedelta(seconds=1)
    assert process_one(db, "pair")
    assert not process_one(db, "pair")
    with Session(db) as session:
        lost = session.get(Run, abandoned.id)
        assert lost.status == "failed" and lost.error == "lease_expired"
        assert session.get(Attempt, attempt_id).run_id != lost.id
        job = session.get(Job, "pair")
        assert job.state == "done"
        rows = comparison(session, job)
        assert [p.change("all") for p in rows] == ["Still correct", "Improved"]
        assert len({s.run.id for p in rows for s in (p.left, p.right)}) == 4
        assert count(session, Review) == count(session, Feedback) == 0


def test_changed_label_hash_fails_closed_and_is_visible_as_incomplete(db):
    with Session(db) as session, session.begin():
        job = enqueue(session, "changed", "pair", dataset(session, "pair")[:1])
        job.manifest = [{**job.manifest[0], "label_hash": "wrong"}]
    assert process_one(db, "changed") and process_one(db, "changed")
    with Session(db) as session:
        job = session.get(Job, "changed")
        (pair,) = comparison(session, job)
        assert job.state == "incomplete" and pair.change("all") == "Incomplete"
        assert pair.left.scores is None and pair.right.scores is None
        assert pair.left.run.status == pair.right.run.status == "failed"


def test_abandoned_queue_retry_can_be_replaced_after_expiry(db, form):
    with Session(db) as session, session.begin():
        run = session.get(Run, form["run_id"])
        run.status = "running"
        run.started = now() - timedelta(minutes=6)
    retry(db, form["snapshot_id"], form["run_id"], "candidate")
    with Session(db) as session:
        assert session.get(Run, form["run_id"]).error == "lease_expired"


def test_sdk_feedback_targets_the_recorded_experiment(db, form, monkeypatch):
    monkeypatch.setattr(reviews.remote, "destination", lambda: "test-workspace")
    with Session(db) as session, session.begin():
        run = session.get(Run, form["run_id"])
        run.remote_id = uid()
        run.versions = {
            **run.versions,
            "experiment_id": "experiment-123",
            "trace_destination": "test-workspace",
        }
    submit(db, **form)
    sender = Mock()
    assert sync_one(db, sender)
    assert sender.call_args.kwargs == {"session_id": "experiment-123"}


@pytest.mark.parametrize("target", [None, "other-workspace", "test-workspace"])
def test_worker_only_traces_jobs_for_original_destination(db, monkeypatch, target):
    monkeypatch.setattr(experiments.remote, "destination", lambda: target)
    with Session(db) as session, session.begin():
        enqueue(session, "check-trace", "pair", dataset(session, "pair"))
    monkeypatch.setattr(experiments.remote, "destination", lambda: "test-workspace")
    traced = Mock(side_effect=lambda s, v, _id: experiments.investigate(s, v))
    monkeypatch.setattr(experiments.remote, "run_traced", traced)
    assert process_one(db, "check-trace")
    matching = target == "test-workspace"
    assert traced.called == matching
    with Session(db) as session:
        attempt = session.scalar(
            select(Attempt).where(Attempt.job_id == "check-trace", Attempt.state == "done")
        )
        run = session.get(Run, attempt.run_id)
        assert bool(run.remote_id) == matching
        assert reviews.remote.matches_destination(run.versions) == matching


@pytest.mark.parametrize("target", [None, "other-workspace"])
def test_mismatched_or_legacy_feedback_waits_without_transmitting(db, form, monkeypatch, target):
    monkeypatch.setattr(reviews.remote, "destination", lambda: "test-workspace")
    with Session(db) as session, session.begin():
        run = session.get(Run, form["run_id"])
        run.remote_id = uid()
        if target:
            run.versions = {**run.versions, "trace_destination": target}
    submit(db, **form)
    sender = Mock()
    assert sync_one(db, sender)
    sender.assert_not_called()
    with Session(db) as session:
        pending = session.scalars(select(Feedback)).one()
        assert pending.attempts == 0 and pending.state == "pending"
    assert not sync_one(db, sender)
    if target:
        monkeypatch.setattr(reviews.remote, "destination", lambda: target)
        future = now() + timedelta(minutes=2)
        monkeypatch.setattr(reviews, "now", lambda: future)
        assert sync_one(db, sender)
        sender.assert_called_once()
