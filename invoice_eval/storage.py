"""Database contracts. Only the workflow/attempt rows change after insertion."""

import hashlib
import json
import os
import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import ClassVar

from dotenv import load_dotenv
from sqlalchemy import JSON, DateTime, ForeignKey, UniqueConstraint, create_engine, event
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

from .domain import Investigation, Snapshot

ROOT = Path(__file__).resolve().parent.parent


def uid():
    return str(uuid.uuid4())


def now():
    return datetime.now(UTC)


def digest(data):
    return hashlib.sha256(
        json.dumps(data, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()


def database_url():
    load_dotenv(ROOT / ".env", interpolate=False)
    if url := os.getenv("DATABASE_URL"):
        return url
    path = ROOT / ".local" / "workbench.db"
    path.parent.mkdir(exist_ok=True)
    return f"sqlite:///{path.as_posix()}"


def connect(url=None):
    engine = create_engine(url or database_url(), pool_pre_ping=True, hide_parameters=True)
    if engine.dialect.name == "sqlite":

        @event.listens_for(engine, "connect")
        def configure(conn, _):
            conn.execute("PRAGMA foreign_keys=ON")
            conn.execute("PRAGMA busy_timeout=15000")

    return engine


class Base(DeclarativeBase):
    type_annotation_map: ClassVar = {dict: JSON, list: JSON, datetime: DateTime(timezone=True)}


class Document(Base):
    __tablename__ = "case_snapshot"
    __table_args__ = (UniqueConstraint("case_id", "revision"),)
    id: Mapped[str] = mapped_column(primary_key=True)  # SHA-256 over the complete snapshot
    case_id: Mapped[str]
    revision: Mapped[int]
    as_of: Mapped[datetime]
    evidence: Mapped[dict]

    @property
    def snapshot(self):
        if digest(self.evidence) != self.id:
            raise ValueError("Snapshot hash mismatch")
        return Snapshot.model_validate(self.evidence)


class Run(Base):
    __tablename__ = "agent_run"
    id: Mapped[str] = mapped_column(primary_key=True, default=uid)
    snapshot_id: Mapped[str] = mapped_column(ForeignKey("case_snapshot.id"), index=True)
    version: Mapped[str]
    versions: Mapped[dict]
    started: Mapped[datetime] = mapped_column(default=now)
    finished: Mapped[datetime | None]
    elapsed_ms: Mapped[int | None]
    status: Mapped[str] = mapped_column(default="running")
    result: Mapped[dict | None]
    error: Mapped[str | None]
    remote_id: Mapped[str | None]
    review_revision: Mapped[int] = mapped_column(default=0)

    @property
    def investigation(self):
        return Investigation.model_validate(self.result) if self.result else None


class QueueItem(Base):
    """The current review attempt. Retries keep old investigations and reviews."""

    __tablename__ = "review_queue"
    snapshot_id: Mapped[str] = mapped_column(ForeignKey("case_snapshot.id"), primary_key=True)
    run_id: Mapped[str] = mapped_column(ForeignKey("agent_run.id"), unique=True)


class Review(Base):
    __tablename__ = "review_event"
    __table_args__ = (UniqueConstraint("run_id", "revision"),)
    id: Mapped[str] = mapped_column(primary_key=True)  # client submit token
    run_id: Mapped[str] = mapped_column(ForeignKey("agent_run.id"))
    revision: Mapped[int]
    reviewer: Mapped[str]
    action: Mapped[str]
    answer: Mapped[dict]
    disputed: Mapped[bool]
    rating: Mapped[int | None]
    preference: Mapped[str]
    created: Mapped[datetime] = mapped_column(default=now)


class Feedback(Base):
    __tablename__ = "feedback_outbox"
    __table_args__ = (UniqueConstraint("review_id", "key"),)
    id: Mapped[str] = mapped_column(primary_key=True, default=uid)
    review_id: Mapped[str] = mapped_column(ForeignKey("review_event.id"))
    key: Mapped[str]
    target: Mapped[str | None]
    payload: Mapped[dict]
    attempts: Mapped[int] = mapped_column(default=0)
    state: Mapped[str]
    due: Mapped[datetime] = mapped_column(default=now)


class Regression(Base):
    __tablename__ = "regression_example"
    __table_args__ = (UniqueConstraint("snapshot_id", "label_hash"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    snapshot_id: Mapped[str] = mapped_column(ForeignKey("case_snapshot.id"))
    review_id: Mapped[str] = mapped_column(ForeignKey("review_event.id"), unique=True)
    label_hash: Mapped[str]
    answer: Mapped[dict]


class Job(Base):
    __tablename__ = "experiment_job"
    id: Mapped[str] = mapped_column(primary_key=True)
    created: Mapped[datetime] = mapped_column(default=now)
    dataset: Mapped[str]
    manifest: Mapped[list]
    baseline: Mapped[str]
    candidate: Mapped[str]
    versions: Mapped[dict]
    trials: Mapped[int]
    state: Mapped[str] = mapped_column(default="queued")
    remote_ids: Mapped[dict | None]


class Attempt(Base):
    __tablename__ = "experiment_case"
    __table_args__ = (UniqueConstraint("job_id", "snapshot_id", "version", "trial"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    job_id: Mapped[str] = mapped_column(ForeignKey("experiment_job.id"))
    snapshot_id: Mapped[str] = mapped_column(ForeignKey("case_snapshot.id"))
    version: Mapped[str]
    trial: Mapped[int]
    state: Mapped[str] = mapped_column(default="queued", index=True)
    lease_until: Mapped[datetime | None]
    run_id: Mapped[str | None] = mapped_column(ForeignKey("agent_run.id"))
    scores: Mapped[dict | None]
