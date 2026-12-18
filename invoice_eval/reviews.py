"""Human verdicts are append-only. Neither approval nor replay initiates payment."""

from datetime import UTC, timedelta

from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from . import remote
from .domain import Reference
from .evaluators import document_ids
from .experiments import execute, new_run
from .storage import Attempt, Document, Feedback, QueueItem, Regression, Review, Run, digest, now


class StaleReview(ValueError):
    pass


def to_reference(decision):
    return Reference.model_validate(decision.model_dump(include=set(Reference.model_fields)))


def submit(
    engine,
    *,
    token,
    run_id,
    snapshot_id,
    revision,
    reviewer,
    action,
    answer=None,
    disputed=False,
    preference="",
    rating=None,
):
    if not reviewer.strip() or action not in ("approve", "correct", "escalate"):
        raise ValueError("Enter a reviewer alias and select an action.")
    if rating not in (None, 0, 1, 2):
        raise ValueError("Choose a rating from 0 to 2.")
    with Session(engine) as session, session.begin():
        if existing := session.get(Review, token):
            if existing.run_id != run_id:
                raise ValueError("This token belongs to another review.")
            return token
        changed = session.execute(
            update(Run)
            .where(Run.id == run_id, Run.snapshot_id == snapshot_id, Run.review_revision == revision)
            .values(review_revision=revision + 1)
        )
        if not changed.rowcount:
            existing = session.get(Review, token)
            if existing and existing.run_id == run_id:
                return token
            raise StaleReview("Another reviewer acted first. Refresh and check the saved decision.")
        run = session.get(Run, run_id)
        if not session.scalar(select(Attempt.id).where(Attempt.run_id == run_id)):
            current = session.get(QueueItem, snapshot_id, with_for_update=True)
            if current and current.run_id != run_id:
                raise StaleReview("A newer investigation is available. Refresh the case.")
        if run.status == "running":
            raise ValueError("Wait for the investigation to finish.")
        snap = session.get(Document, snapshot_id).snapshot
        if action == "approve":
            if not run.result or run.error:
                raise ValueError(
                    "The agent couldn’t finish this check. Try again or review the invoice yourself."
                )
            answer = to_reference(run.investigation.proposal)
        elif action == "escalate":
            disputed = True
            answer = Reference(
                route="manual_review",
                reason="adjudication",
                ids=(),
                invoice_qty=snap.invoice.qty,
                received=None,
                outstanding=None,
            )
        elif not (
            isinstance(answer, Reference)
            and answer.reason.strip()
            and answer.ids
            and set(answer.ids) <= document_ids(snap)
            and len(answer.ids) == len(set(answer.ids))
            and answer.invoice_qty == snap.invoice.qty
            and (answer.received is None or answer.received >= 0)
            and answer.outstanding
            == (None if answer.received is None else max(answer.invoice_qty - answer.received, 0))
        ):
            raise ValueError(
                "Add a reason, select the supporting documents and check that the quantities add up."
            )
        review = Review(
            id=token,
            run_id=run_id,
            revision=revision + 1,
            reviewer=reviewer.strip(),
            action=action,
            answer=answer.model_dump(mode="json"),
            disputed=disputed,
            preference=preference.strip(),
            rating=rating,
        )
        session.add(review)
        session.flush()
        key = "reviewer_agrees" if action != "escalate" else "reviewer_escalated"
        # Feedback excludes reviewer aliases and free-text preferences.
        payload = {
            "key": key,
            "score": int(action != "correct"),
            "comment": f"{action}: {answer.route} / {answer.reason} / {', '.join(answer.ids)}",
        }
        session.add(
            Feedback(
                review_id=token,
                key=key,
                target=run.remote_id,
                payload=payload,
                state="pending" if run.remote_id else "local",
            )
        )
        return token


def promote(engine, event_id):
    try:
        with Session(engine) as session, session.begin():
            review = session.get(Review, event_id)
            if not review or review.action != "correct" or review.disputed:
                raise ValueError(
                    "Save a correction first. If there’s a disagreement, resolve it before adding this case."
                )
            run = session.get(Run, review.run_id, with_for_update=True)
            if run.review_revision != review.revision:
                raise StaleReview("The decision has since changed. Refresh before adding a label.")
            label = {**review.answer, "ids": sorted(review.answer["ids"])}
            key = run.snapshot_id
            session.get(Document, key, with_for_update=True)
            query = select(Regression.id).where(Regression.review_id == event_id)
            if existing := session.scalar(query):
                return existing
            latest = session.scalar(
                select(Regression)
                .where(Regression.snapshot_id == key)
                .order_by(Regression.id.desc())
                .limit(1)
            )
            if latest and latest.answer == label:
                return latest.id
            label_hash = digest([latest.id if latest else None, label])
            row = Regression(snapshot_id=key, label_hash=label_hash, review_id=event_id, answer=label)
            session.add(row)
            session.flush()
            return row.id
    except IntegrityError:
        with Session(engine) as session:
            if existing := session.scalar(query):
                return existing
        raise


def retry(engine, key, previous, version, revision=None):
    with Session(engine, expire_on_commit=False) as session, session.begin():
        old = session.get(Run, previous, with_for_update=True)
        if old and old.status == "running":
            started = old.started if old.started.tzinfo else old.started.replace(tzinfo=UTC)
            if now() - started >= timedelta(minutes=5):
                old.status, old.error, old.finished = "failed", "lease_expired", now()
        if (
            not old
            or old.status == "running"
            or (revision is not None and revision != old.review_revision)
        ):
            raise StaleReview("The investigation changed. Refresh before retrying.")
        snap = session.get(Document, key).snapshot
        run = new_run(session, key, version)
        updated = session.execute(
            update(QueueItem)
            .where(QueueItem.snapshot_id == key, QueueItem.run_id == previous)
            .values(run_id=run.id)
        )
        if not updated.rowcount:
            raise StaleReview("Another attempt is already active. Refresh the case.")
    execute(run, snap)
    with Session(engine) as session, session.begin():
        if session.get(Run, run.id, with_for_update=True).status == "running":
            session.merge(run)
    return run.id


def sync_one(engine, sender=None):
    if sender is None and not remote.enabled():
        return False
    due = (Feedback.state == "pending", Feedback.due <= now())
    with Session(engine, expire_on_commit=False) as session, session.begin():
        item = session.scalar(
            select(Feedback)
            .where(*due)
            .order_by(Feedback.due)
            .limit(1)
            .with_for_update(skip_locked=True)
        )
        if not item:
            return False
        versions = session.scalar(
            select(Run.versions)
            .join(Review, Review.run_id == Run.id)
            .where(Review.id == item.review_id)
        )
        if not remote.matches_destination(versions):
            # Avoid a network request and leave this review pending. Back off
            # without consuming an attempt or starving other workspaces' rows.
            session.execute(
                update(Feedback)
                .where(Feedback.id == item.id, *due)
                .values(due=now() + timedelta(minutes=1))
                .execution_options(synchronize_session=False)
            )
            return True
        claim = session.execute(
            update(Feedback)
            .where(Feedback.id == item.id, *due)
            .values(attempts=Feedback.attempts + 1, due=now() + timedelta(minutes=2))
            .execution_options(synchronize_session=False)
        )
        if not claim.rowcount:
            return False
        experiment_id = versions.get("experiment_id")
    try:
        kwargs = {"session_id": experiment_id} if experiment_id else {}
        (sender or remote.send_feedback)(item.id, item.target, item.payload, **kwargs)
        values = {"state": "sent"}
    except Exception:  # noqa: BLE001 - any unconfirmed SDK write stays in the outbox
        delay = min(3600, 15 * 2 ** min(item.attempts, 8))
        values = {"due": now() + timedelta(seconds=delay)}
    with Session(engine) as session, session.begin():
        session.execute(
            update(Feedback)
            .where(
                Feedback.id == item.id,
                Feedback.state == "pending",
                Feedback.attempts == item.attempts + 1,
            )
            .values(**values)
        )
    return True
