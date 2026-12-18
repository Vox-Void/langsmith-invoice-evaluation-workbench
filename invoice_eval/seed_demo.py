"""Idempotent offline queue and a saved example comparison, with no provider calls."""

from alembic import command
from alembic.config import Config
from sqlalchemy.orm import Session

from .experiments import dataset, enqueue, execute, freeze, new_run, process_one
from .storage import ROOT, Job, QueueItem, connect


def migrate():
    command.upgrade(Config(str(ROOT / "alembic.ini")), "head")


def seed(engine):
    with Session(engine) as session, session.begin():
        cases = dataset(session, "demo")
        for case in cases:
            snapshot = case.snapshot
            key = freeze(session, snapshot)
            if session.get(QueueItem, key) is None:
                run = new_run(session, key, "baseline", allow_trace=False)
                execute(run, snapshot)
                session.add(QueueItem(snapshot_id=key, run_id=run.id))
        if session.get(Job, "demo-v1") is None:
            enqueue(session, "demo-v1", "demo", cases, allow_trace=False)
    while process_one(engine, "demo-v1", allow_trace=False):
        pass


if __name__ == "__main__":
    seed(connect())
    print("Demo ready. Six queue items and one saved comparison.")
