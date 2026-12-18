"""Freeze a comparison at submission. Run one leased, isolated investigation at a time."""

import os
import subprocess
from datetime import timedelta
from functools import lru_cache
from time import perf_counter

from langsmith import uuid7
from sqlalchemy import and_, or_, select, update
from sqlalchemy.orm import Session

from . import remote
from .agent import PROMPT_VERSION, investigate, model_id
from .domain import Case, Reference
from .evaluators import SCORER_VERSION, pairs, score
from .fixtures import load_cases
from .policy import POLICY_VERSION
from .storage import (
    ROOT,
    Attempt,
    Document,
    Job,
    Regression,
    Run,
    digest,
    now,
)
from .tools import TOOL_VERSION

IMPLEMENTATIONS = {
    "baseline": "First receipt",
    "candidate": "All receipts",
    "rules": "Rules only",
    "live": "Live model",
}
SCOPES = {
    "pair": "Receipt pair",
    "demo": "Demo cases A to F",
    "development": "Development",
    "validation": "Validation",
    "regression": "Reviewed corrections",
}


@lru_cache
def commit():
    if os.getenv("GIT_COMMIT"):
        return os.environ["GIT_COMMIT"]
    try:
        return subprocess.check_output(
            ["git", "rev-parse", "HEAD"],
            cwd=ROOT,
            timeout=2,
            stderr=subprocess.DEVNULL,
            text=True,
        ).strip()
    except (OSError, subprocess.SubprocessError):
        return "unversioned"


def versions(version):
    return {
        "model": model_id(version),
        "policy": POLICY_VERSION,
        "tools": TOOL_VERSION,
        "prompt": PROMPT_VERSION,
        "git": commit(),
        "scorer": SCORER_VERSION,
    }


def dataset(session, scope):
    cases = load_cases()
    if scope == "regression":
        # A newer adjudication supersedes a previous label only in future manifests.
        latest = {}
        for row in session.scalars(select(Regression).order_by(Regression.id)):
            latest[row.snapshot_id] = row
        return [
            Case(
                snapshot=session.get(Document, key).snapshot,
                expected=row.answer,
                split="development",
                family="reviewed",
            )
            for key, row in latest.items()
        ]
    if scope in ("pair", "demo"):
        return cases[: 2 if scope == "pair" else 6]
    if scope in ("development", "validation"):
        return [case for case in cases if case.split == scope]
    raise ValueError("This dataset is unavailable.")


def freeze(session, snapshot):
    evidence = snapshot.model_dump(mode="json")
    key = digest(evidence)
    if not session.get(Document, key):
        session.add(
            Document(
                id=key,
                case_id=snapshot.case_id,
                revision=snapshot.revision,
                as_of=snapshot.as_of,
                evidence=evidence,
            )
        )
        session.flush()
    return key


def enqueue(
    session,
    token,
    scope,
    cases,
    baseline="baseline",
    candidate="candidate",
    trials=1,
    *,
    allow_trace=True,
):
    if existing := session.get(Job, token):
        return existing
    if (
        baseline == candidate
        or {baseline, candidate} - IMPLEMENTATIONS.keys()
        or trials not in (1, 3)
        or not 1 <= len(cases) <= 72
    ):
        raise ValueError("Choose two different versions and at least one case.")
    if "live" in (baseline, candidate) and (
        not os.getenv("OPENAI_API_KEY") or not model_id("live") or len(cases) * trials > 6
    ):
        raise ValueError(
            "Check your model settings and limit the comparison to six live runs, including repeats."
        )
    if len({c.snapshot.case_id for c in cases}) != len(cases):
        raise ValueError("Each comparison needs distinct case IDs.")
    manifest = []
    for case in cases:
        if case.split == "holdout":
            raise ValueError("The holdout is locked.")
        expected = case.expected.model_dump(mode="json")
        manifest.append(
            {
                "case_id": case.snapshot.case_id,
                "snapshot_id": freeze(session, case.snapshot),
                "family": case.family,
                "expected": expected,
                "label_hash": digest(expected),
            }
        )
    target = remote.destination() if allow_trace else None
    job = Job(
        id=token,
        dataset=f"{SCOPES[scope]} · {digest(manifest)[:8]}",
        baseline=baseline,
        candidate=candidate,
        manifest=manifest,
        trials=trials,
        versions={v: versions(v) for v in (baseline, candidate)},
        remote_ids={"trace_destination": target} if target else None,
    )
    session.add(job)
    session.flush()
    for item in manifest:
        for trial in range(1, trials + 1):
            for version in (baseline, candidate):
                session.add(
                    Attempt(
                        job_id=token, snapshot_id=item["snapshot_id"], trial=trial, version=version
                    )
                )
    return job


def comparison(session, job):
    keys = [item["snapshot_id"] for item in job.manifest]
    snapshots = {
        d.id: d.snapshot for d in session.scalars(select(Document).where(Document.id.in_(keys)))
    }
    rows = session.execute(
        select(Attempt, Run).outerjoin(Run, Attempt.run_id == Run.id).where(Attempt.job_id == job.id)
    ).all()
    return list(pairs(job, snapshots, rows))


def new_run(session, key, version, *, allow_trace=True):
    target = remote.destination() if allow_trace else None
    metadata = versions(version)
    if target:
        metadata["trace_destination"] = target
    run = Run(
        snapshot_id=key,
        version=version,
        versions=metadata,
        remote_id=str(uuid7()) if target else None,
    )
    session.add(run)
    session.flush()
    return run


def execute(run, snapshot):
    start = perf_counter()
    try:
        result = (
            remote.run_traced(snapshot, run.version, run.remote_id)
            if run.remote_id
            else investigate(snapshot, run.version)
        )
        run.result = result.model_dump(mode="json")
        run.error = result.error
    except Exception as exc:  # noqa: BLE001 - provider boundary, keep the failed attempt
        # Never persist connection strings, model inputs or service responses as errors.
        run.error = type(exc).__name__
    run.finished = now()
    run.elapsed_ms = round((perf_counter() - start) * 1000)
    run.status = "failed" if run.error else "done"


def _claim(engine, job_id, allow_trace):
    available = or_(
        Attempt.state == "queued", and_(Attempt.state == "running", Attempt.lease_until < now())
    )
    with Session(engine, expire_on_commit=False) as session, session.begin():
        query = select(Attempt).where(available).order_by(Attempt.id).limit(1)
        if job_id:
            query = query.where(Attempt.job_id == job_id)
        item = session.scalar(query.with_for_update(skip_locked=True))
        if not item:
            return None
        claimed = session.execute(
            update(Attempt)
            .where(Attempt.id == item.id, available)
            .values(state="running", lease_until=now() + timedelta(minutes=5))
            .execution_options(synchronize_session=False)
        )
        if not claimed.rowcount:
            return None
        if item.run_id:
            old = session.get(Run, item.run_id)
            old.status, old.error, old.finished = "failed", "lease_expired", now()
        job = session.get(Job, item.job_id)
        # Tracing requires agreement at both submission and dispatch. An old
        # local job stays local even when a remote-enabled worker resumes it.
        trace = allow_trace and remote.matches_destination(job.remote_ids or {})
        run = new_run(session, item.snapshot_id, item.version, allow_trace=trace)
        item.run_id = run.id
        job.state = "running"
        record = next(x for x in job.manifest if x["snapshot_id"] == item.snapshot_id)
        return item.id, run, job.versions[item.version], record


def process_one(engine, job_id=None, *, allow_trace=True):
    claim = _claim(engine, job_id, allow_trace)
    if claim is None:
        return False
    item_id, run, frozen, record = claim
    scores = None
    try:
        with Session(engine) as session:
            snapshot = session.get(Document, run.snapshot_id).snapshot
        if frozen != versions(run.version) or digest(record["expected"]) != record["label_hash"]:
            raise ValueError("Worker or label revision changed")
        execute(run, snapshot)
        if run.status == "done":
            scores = score(snapshot, Reference.model_validate(record["expected"]), run.investigation)
    except Exception as exc:  # noqa: BLE001 - scoring failures also need durable rows
        run.status, run.error, run.finished = "failed", type(exc).__name__, now()
    with Session(engine) as session, session.begin():
        item = session.get(Attempt, item_id, with_for_update=True)
        if item.run_id != run.id:
            return True  # The lease expired. Its replacement owns the row.
        session.merge(run)
        item.scores, item.state, item.lease_until = scores, run.status, None
        job = session.get(Job, item.job_id, with_for_update=True)
        states = set(session.scalars(select(Attempt.state).where(Attempt.job_id == job.id)))
        if not states & {"queued", "running"}:
            job.state = "incomplete" if "failed" in states else "done"
    return True
